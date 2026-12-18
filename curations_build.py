#!/usr/bin/env python3
"""Validate lab curation files (SWDB-LAB-1) in curations/ and compile curations-index.json.

Refactored to SRP, explicit I/O typing, and OOP architecture:
- FastaRecord / CurationEntry / RawSiteSnapshot / CurationManifest (immutable models)
- FastaParser (FASTA normalization and single-record parsing)
- CurationValidator (SWDB-LAB-1 schema and SHA-256 integrity validation)
- RawSiteIndexLoader (rebuilt site/ shard loading and raw-drift status classification)
- CurationIndexBuilder (aggregation, visibility filtering, and atomic JSON output)
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

CurationKind = Literal["sequence", "taxonomy", "exclude"]
Visibility = Literal["lab", "public"]
VisibilityMode = Literal["public", "all"]
CurationStatus = Literal["active", "needs_recheck", "retired"]

ACC_RE = re.compile(r"^(?:[A-Za-z0-9_]+\.\d+|[0-9A-Z]{4}_[a-zA-Z0-9]+)$")
SEQ_RE = re.compile(r"^[ACGTURYSWKMBDHVN*-]+$")
SNAPSHOT_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
KINDS: tuple[CurationKind, ...] = ("sequence", "taxonomy", "exclude")
VISIBILITIES: tuple[Visibility, ...] = ("lab", "public")


@dataclass(frozen=True)
class FastaRecord:
    """Normalized single-record FASTA header and uppercase sequence."""

    accession: str
    header: str
    sequence: str

    @property
    def ungapped_bp(self) -> int:
        return len(self.sequence.replace("-", ""))

    @property
    def seq_hash32(self) -> str:
        return hashlib.sha256(self.sequence.encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True)
class CurationEntry:
    """Validated lab curation record derived from a single SWDB-LAB-1 JSON file."""

    id: str
    acc: str
    name: str
    kind: CurationKind
    visibility: Visibility
    reason: str
    at: str
    snapshot: str
    approved_by: str
    approved_at: str
    species: str
    original_hash: str
    original_seq_hash32: str
    copy_hash: str
    header: str
    seq: str
    seq_hash32: str
    bp: int
    header_only: bool
    source_file: str

    def to_index_dict(self, status: CurationStatus, history_count: int) -> dict[str, object]:
        return {
            "id": self.id,
            "acc": self.acc,
            "name": self.name,
            "kind": self.kind,
            "visibility": self.visibility,
            "status": status,
            "reason": self.reason,
            "at": self.at,
            "snapshot": self.snapshot,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "species": self.species,
            "originalHash": self.original_hash,
            "copyHash": self.copy_hash,
            "header": self.header,
            "seq": self.seq,
            "seqHash": self.seq_hash32,
            "bp": self.bp,
            "headerOnly": self.header_only,
            "historyCount": history_count,
        }


@dataclass(frozen=True)
class RawSiteSnapshot:
    """In-memory lookup of live NCBI accessions and their stored sequence hashes."""

    by_acc: dict[str, str]
    by_stem: dict[str, frozenset[str]]

    def classify_status(self, entry: CurationEntry) -> CurationStatus:
        if entry.acc in self.by_acc:
            live_hash = self.by_acc[entry.acc]
            if live_hash and live_hash != entry.original_seq_hash32:
                return "needs_recheck"
            return "active"
        stem = entry.acc.split(".")[0]
        if stem in self.by_stem:
            return "needs_recheck"
        return "retired"


@dataclass(frozen=True)
class CurationManifest:
    """Compiled curations-index.json payload."""

    visibility: VisibilityMode
    generated: str
    entries: dict[str, dict[str, object]]

    def to_dict(self) -> dict[str, object]:
        return {
            "format": 1,
            "visibility": self.visibility,
            "generated": self.generated,
            "count": len(self.entries),
            "entries": self.entries,
        }


class FastaParser:
    """Single-responsibility FASTA normalization and parsing utility."""

    @staticmethod
    def sha256_text(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def normalize_text(text: str) -> str:
        return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")

    @staticmethod
    def extract_accession(header_line: str) -> str:
        first_token = header_line[1:].split()[0]
        pdb_match = re.fullmatch(r"pdb\|([0-9A-Z]{4})\|([a-zA-Z0-9]+)", first_token)
        return f"{pdb_match[1]}_{pdb_match[2]}" if pdb_match else first_token

    @staticmethod
    def strip_site_tags(header_line: str) -> str:
        without_origin = re.sub(
            r"(?: \[BOLD link=[A-Za-z0-9_.()+/-]+\](?: \[[^\]\n]*\])*)? \| (?:NCBI|BOLD|SILVA)$",
            "",
            header_line,
        )
        without_swdb = re.sub(r" SWDB\d+\.\S+", "", without_origin)
        return re.sub(r" \[LAB_EDIT\]", "", without_swdb)

    def parse_single(self, text: str, expected_acc: str) -> FastaRecord:
        raw = self.normalize_text(text)
        newline_idx = raw.find("\n")
        if newline_idx < 2 or not raw.startswith(">") or "\n>" in raw:
            raise ValueError("Expected single FASTA record")
        header_line = raw[:newline_idx]
        accession = self.extract_accession(header_line)
        if accession != expected_acc:
            raise ValueError(f"FASTA header accession mismatch for {expected_acc}")
        sequence = re.sub(r"\s+", "", raw[newline_idx + 1 :]).upper()
        if not sequence or not SEQ_RE.fullmatch(sequence):
            raise ValueError(f"Invalid nucleotide sequence in {expected_acc}")
        return FastaRecord(
            accession=accession,
            header=self.strip_site_tags(header_line),
            sequence=sequence,
        )


class CurationValidator:
    """Validates SWDB-LAB-1 JSON files and produces typed CurationEntry objects."""

    REQUIRED_META_FIELDS: tuple[str, ...] = (
        "acc", "name", "reason", "at", "snapshot", "originalHash", "copyHash", "id"
    )

    def __init__(self, parser: FastaParser | None = None) -> None:
        self._parser = parser or FastaParser()

    def validate_file(self, path: Path) -> CurationEntry:
        data = json.loads(path.read_text(encoding="utf-8"))
        return self.validate_payload(data, source_name=path.name)

    def validate_payload(self, data: dict[str, object], source_name: str) -> CurationEntry:
        if data.get("format") != "SWDB-LAB-1":
            raise ValueError(f"{source_name}: unsupported format (expected SWDB-LAB-1)")
        meta = self._require_dict(data.get("meta"), f"{source_name}: missing meta")
        files = self._require_dict(data.get("files"), f"{source_name}: missing files")
        self._validate_meta_fields(meta, source_name)

        original_text = self._require_str(files.get("original"), f"{source_name}: original must be str")
        copy_text = self._require_str(files.get("copy"), f"{source_name}: copy must be str")
        orig_hash, copy_hash = self._verify_hashes(meta, original_text, copy_text, source_name)

        acc = str(meta["acc"])
        orig_fasta = self._parser.parse_single(original_text, acc)
        copy_fasta = self._parser.parse_single(copy_text, acc)
        if orig_fasta.header == copy_fasta.header and orig_fasta.sequence == copy_fasta.sequence:
            raise ValueError(f"{source_name}: copy is identical to original")

        kind, visibility, approved_by, approved_at, species = self._parse_curation_meta(
            data.get("curation"), source_name
        )
        return CurationEntry(
            id=str(meta["id"]),
            acc=acc,
            name=str(meta["name"]),
            kind=kind,
            visibility=visibility,
            reason=str(meta["reason"]).strip(),
            at=str(meta["at"]),
            snapshot=str(meta["snapshot"]),
            approved_by=approved_by,
            approved_at=approved_at,
            species=species,
            original_hash=orig_hash,
            original_seq_hash32=orig_fasta.seq_hash32,
            copy_hash=copy_hash,
            header=copy_fasta.header,
            seq=copy_fasta.sequence,
            seq_hash32=copy_fasta.seq_hash32,
            bp=copy_fasta.ungapped_bp,
            header_only=orig_fasta.sequence == copy_fasta.sequence,
            source_file=source_name,
        )

    @staticmethod
    def _require_dict(value: object, message: str) -> dict[str, object]:
        if not isinstance(value, dict):
            raise ValueError(message)
        return value

    @staticmethod
    def _require_str(value: object, message: str) -> str:
        if not isinstance(value, str):
            raise ValueError(message)
        return value

    def _validate_meta_fields(self, meta: dict[str, object], source_name: str) -> None:
        for field in self.REQUIRED_META_FIELDS:
            val = meta.get(field)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{source_name}: missing meta.{field}")
        if not ACC_RE.fullmatch(str(meta["acc"])):
            raise ValueError(f"{source_name}: invalid accession {meta['acc']}")
        if len(str(meta["name"])) > 160 or len(str(meta["reason"])) > 1200:
            raise ValueError(f"{source_name}: name or reason exceeds limit")
        if not SNAPSHOT_RE.fullmatch(str(meta["snapshot"])):
            raise ValueError(f"{source_name}: invalid snapshot timestamp")

    def _verify_hashes(
        self, meta: dict[str, object], original: str, copy: str, source_name: str
    ) -> tuple[str, str]:
        orig_hash = self._parser.sha256_text(original)
        copy_hash = self._parser.sha256_text(copy)
        expected_id = self._parser.sha256_text(
            json.dumps(
                [meta["acc"], meta["name"], meta["reason"], meta["at"], meta["snapshot"], orig_hash, copy_hash],
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        if orig_hash != meta["originalHash"] or copy_hash != meta["copyHash"] or expected_id != meta["id"]:
            raise ValueError(f"{source_name}: SHA-256 integrity mismatch")
        return orig_hash, copy_hash

    @staticmethod
    def _parse_curation_meta(
        raw_curation: object, source_name: str
    ) -> tuple[CurationKind, Visibility, str, str, str]:
        cur = raw_curation or {}
        if not isinstance(cur, dict):
            raise ValueError(f"{source_name}: curation metadata must be an object")
        kind = cur.get("kind", "sequence")
        visibility = cur.get("visibility", "lab")
        if kind not in KINDS:
            raise ValueError(f"{source_name}: invalid kind {kind}")
        if visibility not in VISIBILITIES:
            raise ValueError(f"{source_name}: invalid visibility {visibility}")
        return (
            kind,
            visibility,
            str(cur.get("approved_by") or "").strip(),
            str(cur.get("approved_at") or "").strip(),
            str(cur.get("species") or "").strip(),
        )


class RawSiteIndexLoader:
    """Loads accession hashes from a rebuilt site/ directory."""

    def load(self, site_dir: Path) -> RawSiteSnapshot:
        db = json.loads((site_dir / "data.js").read_bytes()[14:])
        by_acc: dict[str, str] = {}
        stems: dict[str, set[str]] = {}
        for idx in range(len(db["shards"])):
            raw = (site_dir / f"i{idx}.js").read_bytes()
            rows = json.loads(gzip.decompress(base64.b64decode(raw[9:-2])))
            for row in rows:
                if row[2] <= 0:
                    continue
                acc = str(row[0])
                by_acc[acc] = str(row[7] or "")
                stems.setdefault(acc.split(".")[0], set()).add(acc)
        return RawSiteSnapshot(
            by_acc=by_acc,
            by_stem={k: frozenset(v) for k, v in stems.items()},
        )


class CurationIndexBuilder:
    """Compiles validated curations into an atomic curations-index.json manifest."""

    def __init__(
        self,
        validator: CurationValidator | None = None,
        site_loader: RawSiteIndexLoader | None = None,
    ) -> None:
        self._validator = validator or CurationValidator()
        self._site_loader = site_loader or RawSiteIndexLoader()

    def discover_files(self, curations_dir: Path) -> list[Path]:
        if not curations_dir.is_dir():
            return []
        return sorted(
            p for p in curations_dir.rglob("*.json")
            if p.is_file() and not p.name.startswith(".")
        )

    def build_manifest(
        self,
        curations_dir: Path,
        visibility_mode: VisibilityMode,
        site_dir: Path | None = None,
    ) -> tuple[CurationManifest, int]:
        files = self.discover_files(curations_dir)
        snapshot = self._site_loader.load(site_dir) if site_dir else None
        grouped: dict[str, list[CurationEntry]] = {}
        seen_ids: set[str] = set()

        for path in files:
            entry = self._validator.validate_file(path)
            if entry.id in seen_ids:
                raise ValueError(f"Duplicate curation id in {path.name}")
            seen_ids.add(entry.id)
            if visibility_mode == "public" and entry.visibility != "public":
                continue
            grouped.setdefault(entry.acc, []).append(entry)

        compiled: dict[str, dict[str, object]] = {}
        for acc, items in sorted(grouped.items()):
            items.sort(key=lambda x: (x.at, x.id))
            latest = items[-1]
            status: CurationStatus = snapshot.classify_status(latest) if snapshot else "active"
            compiled[acc] = latest.to_index_dict(status=status, history_count=len(items))

        manifest = CurationManifest(
            visibility=visibility_mode,
            generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            entries=compiled,
        )
        return manifest, len(files)

    @staticmethod
    def write_atomic(manifest: CurationManifest, output_path: Path) -> None:
        payload = (
            json.dumps(manifest.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
            + b"\n"
        )
        pending = output_path.with_suffix(".pending")
        pending.write_bytes(payload)
        pending.replace(output_path)


def build(
    curations_dir: Path,
    output_path: Path,
    visibility_mode: VisibilityMode,
    site_dir: Path | None,
    check_only: bool,
) -> dict[str, object]:
    """Backward-compatible facade for scripts and CLI callers."""
    builder = CurationIndexBuilder()
    manifest, total_files = builder.build_manifest(curations_dir, visibility_mode, site_dir)
    if not check_only:
        builder.write_atomic(manifest, output_path)
    result = manifest.to_dict()
    print(
        f"Curations verified: {total_files} file(s), "
        f"{result['count']} active accession(s) exported (visibility={visibility_mode})"
    )
    return result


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
