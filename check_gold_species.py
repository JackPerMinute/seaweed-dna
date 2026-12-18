#!/usr/bin/env python3
"""Verify the lab's hand-checked gold_species.json against a rebuilt site/ directory.

Refactored to SRP, explicit I/O typing, and OOP architecture:
- GoldSpeciesSpec / SiteChecklistSnapshot / VerificationReport (immutable models)
- GoldChecklistLoader (parses gold_species.json)
- SiteChecklistLoader (parses rebuilt data.js + index.html embedded tables)
- GoldSpeciesVerifier (runs atomic per-species checks)
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GoldSpeciesSpec:
    """Single expected species record from gold_species.json."""

    canonical: str
    group: str
    korean: str | None
    expected_status: str
    former: str
    manual_algaebase_checked: bool


@dataclass(frozen=True)
class SiteChecklistSnapshot:
    """Read-only view of active taxa, Korean names, and public statuses from site/."""

    active_by_query: dict[str, tuple[dict[str, object], ...]]
    korean_names: dict[str, str]
    public_statuses: dict[str, str]


@dataclass(frozen=True)
class VerificationReport:
    """Aggregated verification outcome for the gold checklist."""

    total: int
    manual_checked: int
    failures: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.failures


class GoldChecklistLoader:
    """Loads and validates gold_species.json into typed GoldSpeciesSpec records."""

    def load(self, gold_path: Path) -> tuple[GoldSpeciesSpec, ...]:
        raw = json.loads(gold_path.read_text(encoding="utf-8"))
        if raw.get("format") != 1 or not isinstance(raw.get("species"), list):
            raise ValueError("Unsupported gold_species.json format")
        return tuple(self._parse_item(item) for item in raw["species"])

    @staticmethod
    def _parse_item(item: dict[str, object]) -> GoldSpeciesSpec:
        return GoldSpeciesSpec(
            canonical=str(item["canonical"]),
            group=str(item["group"]),
            korean=None if item.get("korean") is None else str(item["korean"]),
            expected_status=str(item["expected_status"]),
            former=str(item.get("former") or ""),
            manual_algaebase_checked=bool(item.get("manual_algaebase_checked", False)),
        )


class SiteChecklistLoader:
    """Loads active taxa and embedded HTML tables from a rebuilt site/ directory."""

    KOREAN_RE = re.compile(r'id="koreanNames2026">(.*?)</script>', re.S)
    STATUS_RE = re.compile(r'id="publicStatuses">(.*?)</script>')

    def load(self, site_dir: Path) -> SiteChecklistSnapshot:
        db = json.loads((site_dir / "data.js").read_bytes()[14:])
        html = (site_dir / "index.html").read_text(encoding="utf-8")

        ko_match = self.KOREAN_RE.search(html)
        pub_match = self.STATUS_RE.search(html)
        if not ko_match or not pub_match:
            raise ValueError("Missing embedded tables in site/index.html")

        ko_raw: dict[str, list[object]] = json.loads(ko_match[1])
        pub_raw: list[list[str]] = json.loads(pub_match[1])

        grouped: dict[str, list[dict[str, object]]] = {}
        for entry in db["names"].values():
            grouped.setdefault(str(entry["query"]), []).append(entry)

        return SiteChecklistSnapshot(
            active_by_query={k: tuple(v) for k, v in grouped.items()},
            korean_names={sp: str(pair[0]) for sp, pair in ko_raw.items()},
            public_statuses={sp: str(status) for sp, status in pub_raw},
        )


class GoldSpeciesVerifier:
    """Runs atomic taxonomic checks for every GoldSpeciesSpec against a SiteChecklistSnapshot."""

    def verify(
        self, specs: tuple[GoldSpeciesSpec, ...], snapshot: SiteChecklistSnapshot
    ) -> VerificationReport:
        failures: list[str] = []
        manual_checked = 0
        for spec in specs:
            if spec.manual_algaebase_checked:
                manual_checked += 1
            failures.extend(self._check_korean_name(spec, snapshot))
            failures.extend(self._check_status_and_taxonomy(spec, snapshot))
        return VerificationReport(
            total=len(specs),
            manual_checked=manual_checked,
            failures=tuple(failures),
        )

    @staticmethod
    def _check_korean_name(spec: GoldSpeciesSpec, snapshot: SiteChecklistSnapshot) -> list[str]:
        actual_ko = snapshot.korean_names.get(spec.canonical)
        if actual_ko != spec.korean:
            return [f"{spec.canonical}: Korean name mismatch (expected={spec.korean}, actual={actual_ko})"]
        return []

    def _check_status_and_taxonomy(
        self, spec: GoldSpeciesSpec, snapshot: SiteChecklistSnapshot
    ) -> list[str]:
        if spec.expected_status != "active":
            actual_status = snapshot.public_statuses.get(spec.canonical)
            if actual_status != spec.expected_status:
                return [
                    f"{spec.canonical}: status mismatch (expected={spec.expected_status}, actual={actual_status})"
                ]
            return []

        rows = snapshot.active_by_query.get(spec.canonical)
        if not rows:
            return [f"{spec.canonical}: expected active in data.js, not found"]

        issues: list[str] = []
        groups = {str(r["group"]) for r in rows}
        if groups != {spec.group}:
            issues.append(f"{spec.canonical}: group mismatch (expected={spec.group}, actual={groups})")
        if spec.former and not self._has_former_link(rows, spec.former):
            issues.append(f"{spec.canonical}: expected former name {spec.former} not linked")
        return issues

    @staticmethod
    def _has_former_link(rows: tuple[dict[str, object], ...], former: str) -> bool:
        formers = {str(r.get("former") or "") for r in rows}
        aliases = {str(a) for r in rows for a in (r.get("aliases") or [])}
        return former in formers or former in aliases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=Path("gold_species.json"))
    parser.add_argument("--site", type=Path, required=True, help="Rebuilt site/ directory containing data.js and index.html")
    args = parser.parse_args()

    specs = GoldChecklistLoader().load(args.gold)
    snapshot = SiteChecklistLoader().load(args.site)
    report = GoldSpeciesVerifier().verify(specs, snapshot)

    if not report.passed:
        for msg in report.failures:
            print("FAIL:", msg)
        raise SystemExit(1)

    print(
        f"GOLD SPECIES CHECK PASSED: {report.total}/{report.total} species verified "
        f"(AlgaeBase 수동 확인 완료: {report.manual_checked}/{report.total})"
    )


if __name__ == "__main__":
    main()
