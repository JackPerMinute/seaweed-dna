"""Release guards used by Marine data, Lab curations and SILVA on Actions runners."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def js_object(raw: bytes, prefix: bytes) -> dict[str, Any]:
    if not raw.startswith(prefix):
        raise ValueError("Unexpected public snapshot format")
    value = json.loads(raw[len(prefix):])
    if not isinstance(value, dict):
        raise ValueError("Expected a public snapshot object")
    return value


class PagesReader:
    """Read only public release metadata. Fail closed when Pages is unavailable."""

    @staticmethod
    def read(filename: str) -> bytes:
        if filename not in ("data.js", "recent.js"):
            raise ValueError("Unexpected snapshot filename")
        url = f"https://jackperminute.github.io/seaweed-dna/{filename}?check={time.time_ns()}"
        request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    raw = response.read(12_000_001)
                    if response.status != 200 or not raw or len(raw) > 12_000_000:
                        raise ValueError("Invalid public snapshot response")
                    return raw
            except OSError:
                if attempt == 2:
                    raise RuntimeError("Pages snapshot unavailable. Publication blocked.") from None
                time.sleep(2 ** attempt)
        raise RuntimeError("Pages read exhausted")


class PublicationGuard:
    """Keep the exact Git input blobs and public NCBI snapshot across push retries."""

    INPUTS = {
        "curations": ("curations", "curations_build.py", ".github/CODEOWNERS", "curations-index.json"),
        "silva": ("silva_release.py", "bold_index.py", "bold-index.json", "silva-index.json", "silva-data"),
        "pr2": ("pr2_release.py", "silva_release.py", "bold_index.py", "bold-index.json",
                "external/pr2.json", "external/pr2.sha256", "external/pr2.LICENSE.md"),
    }

    def __init__(self, scope: str) -> None:
        self.scope = scope
        self.paths = (*self.INPUTS[scope], "changes.json", "workflowSupport.py",
                      f".github/workflows/{scope}.yml")
        self.record = Path(os.environ["RUNNER_TEMP"]) / f"{scope}-inputs"

    @staticmethod
    def git(*args: str) -> bytes:
        return subprocess.run(["git", *args], check=True, capture_output=True,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=30).stdout

    def manifest(self, ref: str) -> bytes:
        # Include names and modes so additions, removals and renames are visible.
        return self.git("ls-tree", "-r", "-z", ref, "--", *self.paths)

    def public_input(self) -> bytes:
        # The curation builder never reads Pages for an empty submission directory.
        if self.scope == "curations" and not any(Path("curations").rglob("*.json")):
            return b"empty"
        return sha256(PagesReader.read("data.js")).encode()

    def capture(self) -> None:
        if self.git("status", "--porcelain", "--untracked-files=all", "--", *self.paths):
            raise ValueError("Uncommitted build inputs")
        blobs = self.manifest("HEAD")
        if not blobs:
            raise ValueError("Missing Git inputs")
        self.record.write_bytes(self.public_input() + b"\n" + blobs)
        print(f"{self.scope} Git input manifest SHA-256 {sha256(blobs)}")

    def check_remote(self, blobs: bytes, public: bytes) -> bool:
        self.git("fetch", "origin", "main")
        current = self.manifest("FETCH_HEAD")
        if current == self.manifest("HEAD"):
            return True  # A prior push may have succeeded despite a lost response.
        if current != blobs or self.manifest("HEAD^") != blobs:
            raise ValueError("Git inputs changed. Rebuild from current main.")
        if self.public_input() != public:
            raise ValueError("Published NCBI input changed. Rebuild from current Pages.")
        if self.git("rev-parse", "FETCH_HEAD") != self.git("rev-parse", "HEAD^"):
            try:
                self.git("rebase", "--onto", "FETCH_HEAD", "HEAD^")
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                subprocess.run(["git", "rebase", "--abort"], capture_output=True, timeout=30)
                raise ValueError("Rebase failed. Publication blocked.") from None
        return False

    def publish(self) -> None:
        public, blobs = self.record.read_bytes().split(b"\n", 1)
        for attempt in range(1, 5):
            try:
                if self.check_remote(blobs, public):
                    print("Output already present on main.")
                    return
                self.git("push", "origin", "HEAD:refs/heads/main")
                print(f"{self.scope} published (attempt {attempt}/4).")
                return
            except subprocess.CalledProcessError as exc:
                if re.search(rb"authentication failed|permission denied|error: (401|403)", exc.stderr, re.I):
                    raise RuntimeError("Git authorization failed.") from None
                reason = "git-error"
            except subprocess.TimeoutExpired:
                reason = "timeout"
            if attempt == 4:
                raise RuntimeError("Publication not confirmed. Inspect main before retrying.")
            print(f"::warning::Publication attempt {attempt}/4 failed ({reason}).")
            time.sleep(5 * 2 ** (attempt - 1))


class ReleaseSnapshot:
    """The release feed exists in both Pages and the last committed checkpoint."""

    def __init__(self, state: dict[str, Any]) -> None:
        self.feed = state["recent"]
        if state["roster"] != 2026 or not self.feed.get("snapshot") or self.feed["snapshot"] != state["stamp"]:
            raise ValueError("Inconsistent NCBI checkpoint")

    @property
    def identifier(self) -> str:
        return sha256(json.dumps(self.feed, sort_keys=True, separators=(",", ":")).encode())

    def check(self, raw: bytes) -> None:
        published = js_object(raw, b"window.releaseFeed=")
        if published != self.feed:
            raise ValueError(f"Pages/checkpoint mismatch. Expected feed {self.identifier}. "
                             "Reconcile changes.json with the previous deployment before retrying.")

    @classmethod
    def load(cls, path: Path) -> ReleaseSnapshot:
        return cls(json.loads(path.read_bytes()))


@dataclass(frozen=True)
class DatasetMetadata:
    """Render the crawler snapshot from the final rollout, never the example site/data.js."""

    stamp: str
    counts: dict[str, int]
    bold: int
    silva: int
    union: int

    @classmethod
    def from_site(cls, site: Path) -> DatasetMetadata:
        import bold_release
        import silva_release

        db = js_object((site / "data.js").read_bytes(), b"window.marine=")
        if db["roster"] != 2026:
            raise ValueError("Unexpected release year")
        active = {taxon["query"] for taxon in db["names"].values()}
        root = Path.cwd()
        if not bold_release.verify(root):
            raise ValueError("Missing BOLD release")
        index = json.loads((root / "bold-index.json").read_bytes())
        rows = bold_release.index_rows(root, index)
        table = silva_release.verify(json.loads((root / "silva-index.json").read_bytes()))
        regions = table["SSU"] + table["LSU"]
        union = active | {row[2] for row in rows} | {row[1] for row in regions}
        import pr2_release
        union.update(row[1] for row in pr2_release.verify()["rows"])
        if len(active) != 758 or not union <= set(index["covered"]):
            raise ValueError("Dataset species disagree with the approved checklist")
        return cls(db["success"], db["counts"], len(rows), len(regions), len(union))

    def metrics(self) -> dict[str, int]:
        c = self.counts
        values = [c["verified"], c["records"], c["local"], c["linked"], self.bold, self.silva, self.union]
        if any(type(v) is not int or v < 0 for v in values):
            raise ValueError("Invalid dataset count")
        sequences = c["local"] + c["linked"]
        if c["verified"] != 758 or not 758 <= self.union <= 950 or sequences > c["records"]:
            raise ValueError("Inconsistent dataset totals")
        return {"Checklist species": 950, "NCBI species": c["verified"], "NCBI records": c["records"],
                "NCBI sequences": sequences, "BOLD barcode records": self.bold,
                "SILVA rRNA regions": self.silva, "Species represented across all sources": self.union}

    def render(self, html: str) -> str:
        pattern = r'<script type="application/ld\+json" id="seaweed-dataset-jsonld">(.*?)</script>'
        blocks = list(re.finditer(pattern, html, re.S))
        if len(blocks) != 1 or blocks[0].end() > html.find("</head>"):
            raise ValueError("Expected one Dataset in the document head")
        block = blocks[0]
        raw = block[1]
        data = json.loads(raw)
        metrics = self.metrics()
        if (data["@type"] != "Dataset" or data["@context"] != "https://schema.org"
                or any(m["@type"] != "PropertyValue" for m in data["variableMeasured"])
                or [m["name"] for m in data["variableMeasured"]] != list(metrics)):
            raise ValueError("Unexpected JSON-LD measurement contract")
        stamp = dt.datetime.strptime(self.stamp, "%Y-%m-%d %H:%M:%S")
        data.update(dateModified=stamp.date().isoformat(), version=stamp.isoformat() + "+09:00")
        for item in data["variableMeasured"]:
            item["value"] = metrics[item["name"]]
        # Keep the source formatting stable for byte-for-byte deployment verification.
        for key in ("dateModified", "version"):
            raw = re.sub(r'("' + key + r'"\s*:\s*)"[^"]*"', lambda m: m[1]+json.dumps(data[key]), raw)
        for name, value in metrics.items():
            raw = re.sub(r'("name"\s*:\s*"' + re.escape(name) + r'"\s*,\s*"value"\s*:\s*)\d+',
                         lambda m: m[1] + str(value), raw)
        if json.loads(raw) != data:
            raise ValueError("JSON-LD synchronization incomplete")
        return html[:block.start(1)] + raw + html[block.end(1):]


def render_release(site: Path, checkpoint: Path) -> None:
    snapshot = ReleaseSnapshot.load(checkpoint)
    snapshot.check((site / "recent.js").read_bytes())
    meta = DatasetMetadata.from_site(site)
    if meta.stamp != snapshot.feed["snapshot"]:
        raise ValueError("NCBI and release feed timestamps disagree")
    path = site / "index.html"
    html = meta.render(path.read_text(encoding="utf-8"))
    path.write_text(html, encoding="utf-8")
    digest = sha256(path.read_bytes())
    # This line is consumed by the local deployment verifier.
    print(f"Release snapshot {snapshot.identifier}, HTML SHA-256 {digest}")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print(f"snapshot_id={snapshot.identifier}", file=out)
            print(f"html_sha256={digest}", file=out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for verb in ("capture", "publish"):
        commands.add_parser(verb).add_argument("scope", choices=PublicationGuard.INPUTS)
    commands.add_parser("preflight")
    render = commands.add_parser("render")
    render.add_argument("--site", type=Path, required=True)
    render.add_argument("--checkpoint", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "preflight":
        ReleaseSnapshot.load(Path("changes.json")).check(PagesReader.read("recent.js"))
    elif args.command == "render":
        render_release(args.site, args.checkpoint)
    elif args.command == "capture":
        PublicationGuard(args.scope).capture()
    else:
        PublicationGuard(args.scope).publish()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError) as error:
        raise SystemExit(f"::error::{error}") from None
    except (OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"::error::Release verification failed ({type(error).__name__}).") from None
