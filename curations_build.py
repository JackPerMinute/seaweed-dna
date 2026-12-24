#!/usr/bin/env python3
"""Validate lab curation files (SWDB-LAB-1) in curations/ and compile curations-index.json.

Only name corrections and exclusions are accepted. Both SWDB-LAB-1 files
must contain the exact same sequence body. Decisions default to public.
Publish the latest decision per versioned accession and its prior history
(at, then id), filtering private decisions before grouping.
Use --site for rebuilt shards or --published-site for the public Pages snapshot.
Public workflows require --require-approval. Offline drafts may omit approval fields.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast
from urllib.request import urlopen

CurationKind = Literal["taxonomy", "exclude"]
Visibility = Literal["lab", "private", "public"]
VisibilityMode = Literal["public", "all"]
CurationStatus = Literal["active", "needs_recheck", "unverified", "retired"]

ACC_RE = re.compile(r"^(?:[A-Za-z0-9_]+\.\d+|[0-9A-Z]{4}_[a-zA-Z0-9]+)$")
SEQ_RE = re.compile(r"^[ACGTURYSWKMBDHVN*-]+$")
SNAPSHOT_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
KINDS: tuple[CurationKind, ...] = ("taxonomy", "exclude")
VISIBILITIES: tuple[Visibility, ...] = ("lab", "private", "public")
GROUPS = ("홍조류", "갈조류", "녹조류")
PUBLISHED_SITE = "https://jackperminute.github.io/seaweed-dna/"


@dataclass(frozen=True)
class CurationPolicy:
    kind: CurationKind
    visibility: Visibility
    approved_by: str
    approved_at: str
    species: str
    group: str
    gene: str

    def validate_approval(self, submitted: dt.datetime, *, required: bool) -> None:
        """Validate declared evidence. Repository rules must enforce reviewer identity."""
        if required and self.visibility == "public" and not (self.approved_by and self.approved_at):
            raise ValueError("Public curation requires approved_by and approved_at")
        if self.approved_at:
            if not self.approved_by or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", self.approved_at):
                raise ValueError("Expected approved_by and ISO approval date")
            approved = dt.date.fromisoformat(self.approved_at)
            kst = dt.timezone(dt.timedelta(hours=9))
            if not submitted.astimezone(kst).date() <= approved <= dt.datetime.now(kst).date():
                raise ValueError("Approval date outside submission and current date (KST)")

    @classmethod
    def parse(cls, value: object, source: str) -> CurationPolicy:
        if not isinstance(value, dict):
            raise ValueError(f"{source}: curation must be an object")

        def text(key: str, default: str = "") -> str:
            item = value.get(key, default)
            if not isinstance(item, str) or re.search(r"[\x00-\x1f\x7f]", item):
                raise ValueError(f"{source}: invalid curation.{key}")
            if key in ("kind", "visibility") and item.strip() != item:
                raise ValueError(f"{source}: invalid curation.{key}")
            return item.strip()

        kind = text("kind")
        if kind == "sequence":
            raise ValueError(f"{source}: kind=sequence is forbidden. Source sequences are immutable.")
        visibility = text("visibility", "public")
        if kind not in KINDS or visibility not in VISIBILITIES:
            raise ValueError(f"{source}: expected taxonomy or exclude and valid visibility")
        species, group, gene = text("species"), text("group"), text("gene")
        if kind == "taxonomy":
            if not (species or gene):
                raise ValueError(f"{source}: taxonomy requires species or gene")
            for key, label in (("species", species), ("gene", gene)):
                if len(label) > 160 or any(c in label for c in "[]<>\u2028\u2029"):
                    raise ValueError(f"{source}: invalid curation.{key}")
            if group and group not in GROUPS:
                raise ValueError(f"{source}: invalid curation.group")
        elif species or group or gene:
            raise ValueError(f"{source}: name corrections require taxonomy")
        reviewer, date = text("approved_by"), text("approved_at")
        for key, item in (("approved_by", reviewer), ("approved_at", date)):
            if key in value and (not item or value[key] != item):
                raise ValueError(f"{source}: invalid curation.{key}")
        if len(reviewer) > 100 or re.search(r"[<>\u2028\u2029\u200b-\u200f\u202a-\u202e\ufeff]", reviewer):
            raise ValueError(f"{source}: invalid curation.approved_by")
        return cls(cast(CurationKind, kind), cast(Visibility, visibility),
                   reviewer, date, species, group, gene)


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
    group: str
    gene: str
    original_header_hash16: str
    original_hash: str
    original_seq_hash32: str
    source_file: str

    @property
    def timestamp(self) -> dt.datetime:
        return dt.datetime.fromisoformat(self.at.replace("Z", "+00:00")).astimezone(dt.timezone.utc)

    def to_index_dict(self, status: CurationStatus, stale: bool | None) -> dict[str, object]:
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
            "originalSeqHash": self.original_seq_hash32,
            "originalHeaderHash": self.original_header_hash16,
            "originalHash": self.original_hash,
            "species": self.species,
            "group": self.group,
            "gene": self.gene,
            "stale": stale,
        }


@dataclass(frozen=True)
class RawSiteSnapshot:
    """Compare version and bases independently of mutable descriptions."""

    by_acc: dict[str, str]
    by_stem: dict[str, frozenset[str]]
    shard_hashes: dict[str, str] = field(default_factory=dict)

    def classify_status(self, entry: CurationEntry) -> CurationStatus:
        return self.compare(entry)[0]

    def compare(self, entry: CurationEntry) -> tuple[CurationStatus, bool | None]:
        """stale is null for an unavailable comparison or a retired accession."""
        acc = entry.acc
        if acc not in self.by_acc:
            if acc.split(".")[0] in self.by_stem:
                return "needs_recheck", True
            return "retired", None
        if not self.by_acc[acc]:
            return "unverified", None
        if (self.by_acc[acc] != entry.original_seq_hash32
                or self.shard_hashes.get(acc, self.by_acc[acc]) != entry.original_seq_hash32):
            return "needs_recheck", True
        return "active", False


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
    def body(text: str) -> str:
        """Return an already validated FASTA body without normalization."""
        return re.split(r"\r\n?|\n", text, maxsplit=1)[1]

    @staticmethod
    def extract_accession(header_line: str) -> str:
        if not header_line[1:].strip() or header_line[1].isspace():
            raise ValueError("Missing FASTA accession")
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
        return re.sub(r" \[LAB_(?:EDIT|CURATED [^\]]*)\]", "", without_swdb)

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

    def __init__(self, parser: FastaParser | None = None, *, require_approval: bool = False) -> None:
        self._parser = parser or FastaParser()
        self._require_approval = require_approval

    def validate_file(self, path: Path) -> CurationEntry:
        if path.is_symlink():
            raise ValueError("Curation files cannot be symlinks")
        data = json.loads(path.read_text(encoding="utf-8"))
        return self.validate_payload(data, source_name=path.name)

    def validate_payload(self, data: object, source_name: str) -> CurationEntry:
        data = self._require_dict(data, f"{source_name}: expected object")
        if data.get("format") != "SWDB-LAB-1":
            raise ValueError(f"{source_name}: unsupported format (expected SWDB-LAB-1)")
        policy = CurationPolicy.parse(data.get("curation"), source_name)
        meta = self._require_dict(data.get("meta"), f"{source_name}: missing meta")
        files = self._require_dict(data.get("files"), f"{source_name}: missing files")
        self._validate_meta_fields(meta, source_name)

        original_text = self._require_str(files.get("original"), f"{source_name}: original must be str")
        copy_text = self._require_str(files.get("copy"), f"{source_name}: copy must be str")
        orig_hash = self._verify_hashes(meta, original_text, copy_text, source_name)

        acc = str(meta["acc"])
        orig_fasta = self._parser.parse_single(original_text, acc)
        if copy_text != original_text:
            self._parser.parse_single(copy_text, acc)
            # Header changes are ignored. Preserve body case, gaps and wrapping exactly.
            if self._parser.body(original_text) != self._parser.body(copy_text):
                raise ValueError(f"{source_name}: {policy.kind} cannot change the sequence body")
        if policy.species == meta["name"] and not (policy.group or policy.gene):
            raise ValueError(f"{source_name}: taxonomy has no correction")
        at = dt.datetime.fromisoformat(str(meta["at"]).replace("Z", "+00:00"))
        if at.tzinfo is None:
            raise ValueError(f"{source_name}: meta.at must include a time zone")
        policy.validate_approval(at, required=self._require_approval)
        return CurationEntry(
            id=str(meta["id"]),
            acc=acc,
            name=str(meta["name"]),
            kind=policy.kind,
            visibility=policy.visibility,
            reason=str(meta["reason"]).strip(),
            at=str(meta["at"]),
            snapshot=str(meta["snapshot"]),
            approved_by=policy.approved_by,
            approved_at=policy.approved_at,
            species=policy.species,
            group=policy.group,
            gene=policy.gene,
            original_header_hash16=self._parser.sha256_text(orig_fasta.header)[:16],
            original_hash=orig_hash,
            original_seq_hash32=orig_fasta.seq_hash32,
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
    ) -> str:
        orig_hash = self._parser.sha256_text(original)
        copy_hash = orig_hash if copy == original else self._parser.sha256_text(copy)
        expected_id = self._parser.sha256_text(
            json.dumps(
                [meta["acc"], meta["name"], meta["reason"], meta["at"], meta["snapshot"], orig_hash, copy_hash],
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        if orig_hash != meta["originalHash"] or copy_hash != meta["copyHash"] or expected_id != meta["id"]:
            raise ValueError(f"{source_name}: SHA-256 integrity mismatch")
        return orig_hash


class SiteSource:
    """Read only the known data and shard filenames, never execute the scripts."""

    def __init__(self, directory: Path | None) -> None:
        self.directory = directory

    def read(self, filename: str) -> bytes:
        if self.directory is not None:
            return (self.directory / filename).read_bytes()
        with urlopen(PUBLISHED_SITE + filename, timeout=30) as response:
            return response.read()

    def shard(self, prefix: str, page: int) -> object:
        if type(page) is not int or page < 0:
            raise ValueError("Invalid shard number")
        raw = self.read(f"{prefix}{page}.js").strip().removesuffix(b";")
        if not raw.startswith(b'payload("') or not raw.endswith(b'")'):
            raise ValueError("Invalid site shard")
        return json.loads(gzip.decompress(base64.b64decode(raw[9:-2], validate=True)))


class RawSiteIndexLoader:
    """Scan index shards; fetch only sequence pages needed for visible decisions."""

    def load(self, site_dir: Path | None, wanted: set[str] | None = None) -> RawSiteSnapshot:
        source = SiteSource(site_dir)
        raw = source.read("data.js")
        if not raw.startswith(b"window.marine="):
            raise ValueError("Invalid site metadata")
        db = json.loads(raw[14:].strip().removesuffix(b";"))
        if "shards" not in db or not isinstance(db["shards"], list):
            raise ValueError("Provide a rebuilt site with index shards")
        if db.get("counts", {}).get("records", sum(db["shards"])) != sum(db["shards"]):
            raise ValueError("Incomplete site metadata")
        by_acc: dict[str, str] = {}
        shard_hashes: dict[str, str] = {}
        stems: dict[str, set[str]] = {}
        pages: dict[int, list[str]] = {}
        targets = {a.split(".")[0] for a in wanted} if wanted is not None else None
        for idx, size in enumerate(db["shards"]):
            rows = source.shard("i", idx)
            if not isinstance(rows, list) or len(rows) != size:
                raise ValueError(f"Incomplete index shard i{idx}")
            for row in rows:
                acc = row[0]
                stem = acc.split(".")[0]
                if row[2] <= 0 or (targets is not None and stem not in targets):
                    continue
                if acc in by_acc:
                    raise ValueError("Duplicate site accession")
                by_acc[acc] = row[7] if row[6] else ""
                stems.setdefault(stem, set()).add(acc)
                if row[6] and (wanted is None or acc in wanted):
                    pages.setdefault(row[5], []).append(acc)
        for page, accessions in sorted(pages.items()):
            pack = source.shard("s", page)
            if not isinstance(pack, dict):
                raise ValueError("Invalid sequence shard")
            for acc in accessions:
                header, seq = pack[acc]
                if not header.startswith(">") or FastaParser.extract_accession(header) != acc:
                    raise ValueError(f"Sequence shard accession mismatch for {acc}")
                shard_hashes[acc] = FastaParser.sha256_text(seq)[:32]
        if site_dir is None and raw != source.read("data.js"):
            raise ValueError("Published snapshot changed during verification")
        return RawSiteSnapshot(by_acc, {k: frozenset(v) for k, v in stems.items()},
                               shard_hashes)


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
        if not curations_dir.is_dir() or curations_dir.is_symlink():
            raise ValueError("Expected a curations directory")
        return sorted(
            p for p in curations_dir.rglob("*.json")
            if p.is_file() or p.is_symlink()
        )

    def build_manifest(
        self,
        curations_dir: Path,
        visibility_mode: VisibilityMode,
        site_dir: Path | None = None,
        *, published_site: bool = False,
    ) -> tuple[CurationManifest, int]:
        if visibility_mode not in ("public", "all"):
            raise ValueError("Invalid visibility mode")
        if published_site and (site_dir is not None or visibility_mode != "public"):
            raise ValueError("Published site lookup is for public builds only")
        files = self.discover_files(curations_dir)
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

        snapshot = None
        if grouped and (site_dir is not None or published_site):
            snapshot = self._site_loader.load(site_dir, set(grouped))
        compiled: dict[str, dict[str, object]] = {}
        for acc, items in sorted(grouped.items()):
            items.sort(key=lambda x: (x.timestamp, x.id))
            decisions = []
            for entry in items:
                status, stale = snapshot.compare(entry) if snapshot else ("unverified", None)
                decisions.append(entry.to_index_dict(status, stale))
            item = decisions.pop()
            item["historyCount"] = len(items)
            item["history"] = decisions
            compiled[acc] = item

        manifest = CurationManifest(
            visibility=visibility_mode,
            # Logical timestamp, independent of execution time and private edits.
            generated=max((items[-1].timestamp.isoformat(timespec="microseconds")
                           for items in grouped.values()), default=""),
            entries=compiled,
        )
        return manifest, len(files)

    @staticmethod
    def write_atomic(manifest: CurationManifest, output_path: Path) -> None:
        payload = (
            json.dumps(manifest.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
            + b"\n"
        )
        stream = tempfile.NamedTemporaryFile(dir=output_path.parent, delete=False)
        pending = Path(stream.name)
        try:
            with stream:
                stream.write(payload)
            pending.replace(output_path)
        finally:
            pending.unlink(missing_ok=True)


def build(
    curations_dir: Path,
    output_path: Path,
    visibility_mode: VisibilityMode,
    site_dir: Path | None,
    check_only: bool,
    *, published_site: bool = False,
    require_approval: bool = False,
) -> dict[str, object]:
    """Backward-compatible facade for scripts and CLI callers."""
    builder = CurationIndexBuilder(validator=CurationValidator(require_approval=require_approval))
    manifest, total_files = builder.build_manifest(curations_dir, visibility_mode, site_dir, published_site=published_site)
    if not check_only:
        builder.write_atomic(manifest, output_path)
    result = manifest.to_dict()
    statuses = [item["status"] for item in manifest.entries.values()]
    print(
        f"Curations verified: {total_files} file(s), "
        f"{result['count']} accession(s) (visibility={visibility_mode}, "
        f"active={statuses.count('active')}, needs_recheck={statuses.count('needs_recheck')}, "
        f"unverified={statuses.count('unverified')}, retired={statuses.count('retired')})"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curations-dir", type=Path, default=Path("curations"))
    parser.add_argument("--output", type=Path, default=Path("curations-index.json"))
    parser.add_argument("--visibility", choices=("public", "all"), default="public")
    sites = parser.add_mutually_exclusive_group()
    sites.add_argument("--published-site", action="store_true", help="Compare public records to Pages shards")
    sites.add_argument("--site", type=Path, help="Optional rebuilt site/ directory to detect NCBI raw drift")
    parser.add_argument("--check-only", action="store_true", help="Validate files without writing output")
    parser.add_argument("--require-approval", action="store_true", help="Require public reviewer and approval date")
    args = parser.parse_args()
    build(args.curations_dir, args.output, args.visibility, args.site, args.check_only,
          published_site=args.published_site, require_approval=args.require_approval or args.published_site)


if __name__ == "__main__":
    main()
