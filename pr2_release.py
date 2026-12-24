"""Public PR2 nuclear SSU subset. https://github.com/pr2database/pr2database"""
from __future__ import annotations

import argparse
import collections
import gzip
import io
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from bold_index import ROSTER
from silva_release import LIVE, check, context, payload, read_url, sha

ROOT = Path("external")
INDEX = ROOT / "pr2.json"
CHECKSUM = ROOT / "pr2.sha256"
NOTICE = ROOT / "pr2.LICENSE.md"
LICENSE_SHA = "73de16640ec3028e7d71d4147b311f6fefaabef4be5acf3f489bbc5ef1c2d477"
BASE = "https://github.com/pr2database/pr2database/releases/download/"
LATEST = "https://api.github.com/repos/pr2database/pr2database/releases/latest"
PIN = "5.1.1"
PIN_SHA = "b9cef85537b49bf54d1033ad38a6cce1875123fb9f7c7c8f442aadccd2bbb8f5"
GROUPS = {"Rhodophyta": "홍조류", "Chlorophyta": "녹조류", "Phaeophyceae": "갈조류"}
ID = re.compile(r"[A-Z]+[0-9]+\.[0-9]+\.[0-9]+_(?:U|UC|R|G)")
DNA = re.compile("[ACGTRYSWKMBDHVN]+")


@dataclass(frozen=True)
class Release:
    version: str
    digest: str

    @property
    def key(self) -> tuple[int, ...]:
        check(bool(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", self.version)), "Invalid PR2 version")
        return tuple(map(int, self.version.split(".")))

    @property
    def url(self) -> str:
        v = self.version
        return f"{BASE}v{v}/pr2_version_{v}_SSU_taxo_long.fasta.gz"

    def validate(self) -> None:
        check(self.key >= (5, 1, 1) and bool(re.fullmatch("[0-9a-f]{64}", self.digest)), "Invalid release")
        check(self.key != (5, 1, 1) or self.digest == PIN_SHA, "PR2 pin changed")
        check(sha(NOTICE.read_bytes()) == LICENSE_SHA, "Missing or changed MIT notice")

    @classmethod
    def latest(cls) -> Release:
        data = json.loads(read_url(LATEST))
        check(data["draft"] is False and data["prerelease"] is False, "Not a final release")
        v = data["tag_name"].removeprefix("v")
        candidate = cls(v, "")
        check(data["tag_name"] == "v" + v and candidate.key >= (5, 1, 1), "Invalid tag")
        asset, = [a for a in data["assets"] if a["browser_download_url"] == candidate.url]
        check(asset["state"] == "uploaded" and asset["digest"].startswith("sha256:"), "Missing digest")
        release = cls(v, asset["digest"][7:])
        release.validate()
        notice = read_url(f"https://raw.githubusercontent.com/pr2database/pr2database/v{v}/LICENSE.md")
        check(sha(notice) == LICENSE_SHA, "Review PR2 license change")
        return release


class Checklist:
    def __init__(self, site: Path | None) -> None:
        def read() -> bytes:
            return (site / "data.js").read_bytes() if site else read_url(LIVE + "data.js", 12_000_000)
        snapshot = read()
        self.active, _, self.genera, self.acc = context(site)
        check(read() == snapshot and len(self.active) == 758, "Inconsistent NCBI snapshot")
        self.names = {s: s for s in roster()}
        aliases = collections.defaultdict(set)
        for t in json.loads(snapshot[14:])["names"].values():
            for label in (t["name"], t.get("former"), *t["aliases"]):
                if label and (label != t["base"] or t.get("aphia") or t.get("algaebase")):
                    aliases[label].add(t["query"])
        for label, targets in aliases.items():
            if len(targets) == 1:
                self.names.setdefault(label, next(iter(targets)))

    def matches(self, ident: str, name: str, group: str, original: str) -> bool:
        genus = name.split()[0]
        return (self.names.get(original) == name
                and (self.active[name] == group if name in self.active else self.genera[genus] == {group})
                and self.acc.get(ident.split(".")[0].encode(), name) == name)

    def match(self, fields: list[str]) -> tuple[str, str, str] | None:
        if (len(fields) != 13 or fields[1:3] != ["18S_rRNA", "nucleus"]
                or fields[4] != "Eukaryota" or not ID.fullmatch(fields[0])):
            return None
        original = fields[-1].replace("_", " ")
        name = self.names.get(original)
        groups = {GROUPS[g] for g in fields[5:11] if g in GROUPS}
        if not name or len(groups) != 1 or original.split()[0] != fields[-2]:
            return None
        group = groups.pop()
        return (name, group, original) if self.matches(fields[0], name, group, original) else None


def roster() -> set[str]:
    names = set(json.loads(Path("bold-index.json").read_bytes())["covered"])
    check(len(names) == 950 and sha(json.dumps(sorted(names), separators=(",", ":")).encode()) == ROSTER,
          "Invalid PR2 checklist")
    return names


def fasta(raw: bytes) -> Iterator[tuple[list[str], str]]:
    header, parts, size = [], [], 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        for line in stream:
            size += len(line)
            check(size <= 1_000_000_000, "Oversized expanded FASTA")
            if line.startswith(b">"):
                if header:
                    yield header, b"".join(parts).decode("ascii")
                header, parts = line[1:].rstrip().decode().split("|"), []
            else:
                check(bool(header), "Missing FASTA header")
                parts.append(line.rstrip(b"\r\n"))
    if header:
        yield header, b"".join(parts).decode("ascii")


def build(release: Release, raw: bytes, checklist: Checklist) -> dict:
    release.validate()
    check(sha(raw) == release.digest, "PR2 upstream checksum mismatch")
    rows, scanned = [], 0
    for fields, seq in fasta(raw):
        scanned += 1
        match = checklist.match(fields)
        if match:
            rows.append([fields[0], *match, sha(seq.encode()), seq])
    rows.sort()
    return dict(format=1, release=release.version, source=release.url, sha256=release.digest,
                license="MIT", roster=ROSTER, scanned=scanned, count=len(rows),
                species=len({r[1] for r in rows}), rows=rows)


def validate(data: dict, checklist: Checklist | None = None) -> None:
    release = Release(data["release"], data["sha256"])
    release.validate()
    check(data["source"] == release.url and data["license"] == "MIT" and data["format"] == 1
          and data["roster"] == ROSTER, "Invalid PR2 provenance")
    names, seen, matched = roster(), set(), set()
    for ident, name, group, orig, digest, seq in data["rows"]:
        check(ID.fullmatch(ident) and ident not in seen and group in GROUPS.values()
              and name in names and bool(re.fullmatch(r"[A-Z][a-z]+ [a-z-]+(?: (?:var|subsp|f)\. [a-z-]+)?", orig))
              and DNA.fullmatch(seq) and sha(seq.encode()) == digest, f"Invalid PR2 record {ident[:40]}")
        check(checklist is None or checklist.matches(ident, name, group, orig), "PR2 match changed")
        seen.add(ident)
        matched.add(name)
    check(data["count"] == len(seen) >= 500 and data["species"] == len(matched) >= 100
          and data["scanned"] >= 200000, "Incomplete PR2 subset")


def verify(checklist: Checklist | None = None) -> dict:
    raw = INDEX.read_bytes()
    check(sha(raw) + "\n" == CHECKSUM.read_text(), "PR2 subset checksum mismatch")
    data = json.loads(raw)
    validate(data, checklist)
    return data


def publish(data: dict, checklist: Checklist) -> None:
    validate(data, checklist)
    raw = payload(data)
    with tempfile.TemporaryDirectory(dir=ROOT) as stage:
        index, digest = Path(stage) / INDEX.name, Path(stage) / CHECKSUM.name
        index.write_bytes(raw)
        digest.write_text(sha(raw) + "\n")
        index.replace(INDEX)
        digest.replace(CHECKSUM)


def refresh(site: Path | None) -> dict:
    old = verify()
    previous = Release(old["release"], old["sha256"])
    release = Release.latest()
    if release == previous:
        return old
    check(release.key > previous.key, "Review changed digest or rollback")
    checklist = Checklist(site)
    data = build(release, read_url(release.url, 125_000_000), checklist)
    for key in ("count", "species", "scanned"):
        check(old[key] * .9 <= data[key] <= old[key] * 2, "Review unexpected PR2 size change")
    publish(data, checklist)
    return verify(checklist)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("local", "verify", "refresh"))
    parser.add_argument("--site", type=Path)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    if args.action == "local":
        check(args.site and args.source, "Missing local inputs")
        checklist = Checklist(args.site)
        publish(build(Release(PIN, PIN_SHA), args.source.read_bytes(), checklist), checklist)
        data = verify(checklist)
    elif args.action == "refresh":
        data = refresh(args.site)
    else:
        data = verify(Checklist(args.site) if args.site else None)
    print(json.dumps({k: v for k, v in data.items() if k != "rows"}))


if __name__ == "__main__":
    main()
