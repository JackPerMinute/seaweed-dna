#!/usr/bin/env python3
"""Validate lab curation files (SWDB-LAB-1) in curations/ and compile curations-index.json.

Design guarantees:
- Append-only lab curations are never overwritten by automated raw-data sync.
- Default visibility is 'lab' (private/NAS only); '--visibility public' emits only
  curations explicitly marked visibility='public'.
- Optional '--site' checks every curation against the current NCBI raw index to mark
  status as 'active', 'needs_recheck' (NCBI updated/version bumped), or 'retired'.
- Writes curations-index.json atomically (.pending -> replace) for NAS safety.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import json
import re
from pathlib import Path

ACC_RE = re.compile(r"^(?:[A-Za-z0-9_]+\.\d+|[0-9A-Z]{4}_[a-zA-Z0-9]+)$")
SEQ_RE = re.compile(r"^[ACGTURYSWKMBDHVN*-]+$")
KINDS = ("sequence", "taxonomy", "exclude")
VISIBILITIES = ("lab", "public")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_file(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")


def remote_id(header: str) -> str:
    first = header[1:].split()[0]
    m = re.fullmatch(r"pdb\|([0-9A-Z]{4})\|([a-zA-Z0-9]+)", first)
    return f"{m[1]}_{m[2]}" if m else first


def strip_origin(header: str) -> str:
    return re.sub(
        r"(?: \[BOLD link=[A-Za-z0-9_.()+/-]+\](?: \[[^\]\n]*\])*)? \| (?:NCBI|BOLD|SILVA)$",
        "",
        header,
    )


def parse_single_fasta(text: str, expected_acc: str) -> tuple[str, str]:
    raw = normalize_file(text)
    end = raw.find("\n")
    if end < 2 or not raw.startswith(">") or "\n>" in raw:
        raise ValueError("Expected single FASTA record")
    line = raw[:end]
    if remote_id(line) != expected_acc:
        raise ValueError(f"FASTA header accession mismatch for {expected_acc}")
    seq = re.sub(r"\s+", "", raw[end + 1 :]).upper()
    if not seq or not SEQ_RE.fullmatch(seq):
        raise ValueError(f"Invalid nucleotide sequence in {expected_acc}")
    clean_header = strip_origin(
        re.sub(r" \[LAB_EDIT\]", "", re.sub(r" SWDB\d+\.\S+", "", line))
    )
    return clean_header, seq


def load_site_index(site_dir: Path) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Return (acc -> seq_hash32, stem -> set of live accs) from rebuilt site/."""
    db = json.loads((site_dir / "data.js").read_bytes()[14:])
    by_acc: dict[str, str] = {}
    by_stem: dict[str, set[str]] = {}
    for i in range(len(db["shards"])):
        raw = (site_dir / f"i{i}.js").read_bytes()
        rows = json.loads(gzip.decompress(base64.b64decode(raw[9:-2])))
        for row in rows:
            if row[2] <= 0:
                continue
            acc = row[0]
            by_acc[acc] = row[7] or ""
            stem = acc.split(".")[0]
            by_stem.setdefault(stem, set()).add(acc)
    return by_acc, by_stem


def validate_curation(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "SWDB-LAB-1":
        raise ValueError(f"{path.name}: unsupported format (expected SWDB-LAB-1)")
    meta = data.get("meta")
    files = data.get("files")
    if not isinstance(meta, dict) or not isinstance(files, dict):
        raise ValueError(f"{path.name}: missing meta or files")

    for field in ("acc", "name", "reason", "at", "snapshot", "originalHash", "copyHash", "id"):
        if not isinstance(meta.get(field), str) or not meta[field].strip():
            raise ValueError(f"{path.name}: missing meta.{field}")

    acc = meta["acc"]
    if not ACC_RE.fullmatch(acc):
        raise ValueError(f"{path.name}: invalid accession {acc}")
    if len(meta["name"]) > 160 or len(meta["reason"]) > 1200:
        raise ValueError(f"{path.name}: name or reason exceeds limit")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", meta["snapshot"]):
        raise ValueError(f"{path.name}: invalid snapshot timestamp")

    original = files.get("original")
    copy = files.get("copy")
    if not isinstance(original, str) or not isinstance(copy, str):
        raise ValueError(f"{path.name}: original and copy must be strings")

    orig_hash = sha256_text(original)
    copy_hash = sha256_text(copy)
    expected_id = sha256_text(
        json.dumps(
            [acc, meta["name"], meta["reason"], meta["at"], meta["snapshot"], orig_hash, copy_hash],
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    if orig_hash != meta["originalHash"] or copy_hash != meta["copyHash"] or expected_id != meta["id"]:
        raise ValueError(f"{path.name}: SHA-256 integrity mismatch")

    orig_header, orig_seq = parse_single_fasta(original, acc)
    copy_header, copy_seq = parse_single_fasta(copy, acc)
    if orig_header == copy_header and orig_seq == copy_seq:
        raise ValueError(f"{path.name}: copy is identical to original")

    cur = data.get("curation") or {}
    if not isinstance(cur, dict):
        raise ValueError(f"{path.name}: curation metadata must be an object")
    kind = cur.get("kind", "sequence")
    visibility = cur.get("visibility", "lab")
    if kind not in KINDS:
        raise ValueError(f"{path.name}: invalid kind {kind}")
    if visibility not in VISIBILITIES:
        raise ValueError(f"{path.name}: invalid visibility {visibility}")

    return {
        "id": meta["id"],
        "acc": acc,
        "name": meta["name"],
        "kind": kind,
        "visibility": visibility,
        "reason": meta["reason"].strip(),
        "at": meta["at"],
        "snapshot": meta["snapshot"],
        "approved_by": str(cur.get("approved_by") or "").strip(),
        "approved_at": str(cur.get("approved_at") or "").strip(),
        "species": str(cur.get("species") or "").strip(),
        "originalHash": orig_hash,
        "originalSeqHash": sha256_text(orig_seq)[:32],
        "copyHash": copy_hash,
        "header": copy_header,
        "seq": copy_seq,
        "seqHash": sha256_text(copy_seq)[:32],
        "bp": len(copy_seq.replace("-", "")),
        "headerOnly": orig_seq == copy_seq,
        "sourceFile": path.name,
    }


def determine_status(entry: dict, by_acc: dict[str, str], by_stem: dict[str, set[str]]) -> str:
    acc = entry["acc"]
    stem = acc.split(".")[0]
    if acc in by_acc:
        live_hash = by_acc[acc]
        if live_hash and live_hash != entry["originalSeqHash"]:
            return "needs_recheck"
        return "active"
    if stem in by_stem:
        return "needs_recheck"
    return "retired"


def build(curations_dir: Path, output_path: Path, visibility_mode: str, site_dir: Path | None, check_only: bool) -> dict:
    files = sorted(
        p for p in curations_dir.rglob("*.json")
        if p.is_file() and not p.name.startswith(".")
    ) if curations_dir.is_dir() else []

    by_acc, by_stem = load_site_index(site_dir) if site_dir else ({}, {})
    grouped: dict[str, list[dict]] = {}
    seen_ids: set[str] = set()

    for path in files:
        entry = validate_curation(path)
        if entry["id"] in seen_ids:
            raise ValueError(f"Duplicate curation id in {path.name}")
        seen_ids.add(entry["id"])
        if visibility_mode == "public" and entry["visibility"] != "public":
            continue
        entry["status"] = determine_status(entry, by_acc, by_stem) if site_dir else "active"
        grouped.setdefault(entry["acc"], []).append(entry)

    compiled: dict[str, dict] = {}
    for acc, items in sorted(grouped.items()):
        items.sort(key=lambda x: (x["at"], x["id"]))
        latest = dict(items[-1])
        latest["historyCount"] = len(items)
        latest.pop("originalSeqHash", None)
        latest.pop("sourceFile", None)
        compiled[acc] = latest

    manifest = {
        "format": 1,
        "visibility": visibility_mode,
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "count": len(compiled),
        "entries": compiled,
    }

    if not check_only:
        payload = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"
        pending = output_path.with_suffix(".pending")
        pending.write_bytes(payload)
        pending.replace(output_path)

    print(
        f"Curations verified: {len(files)} file(s), "
        f"{len(compiled)} active accession(s) exported (visibility={visibility_mode})"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curations-dir", type=Path, default=Path("curations"))
    parser.add_argument("--output", type=Path, default=Path("curations-index.json"))
    parser.add_argument("--visibility", choices=("public", "all"), default="public")
    parser.add_argument("--site", type=Path, help="Optional rebuilt site/ directory to detect NCBI raw drift")
    parser.add_argument("--check-only", action="store_true", help="Validate files without writing output")
    args = parser.parse_args()
    build(args.curations_dir, args.output, args.visibility, args.site, args.check_only)


if __name__ == "__main__":
    main()
