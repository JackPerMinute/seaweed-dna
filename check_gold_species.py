#!/usr/bin/env python3
"""Verify the lab's hand-checked gold_species.json against the rebuilt site/ and index.html."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=Path("gold_species.json"))
    parser.add_argument("--site", type=Path, required=True, help="Rebuilt site/ directory containing data.js and index.html")
    args = parser.parse_args()

    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    if gold.get("format") != 1:
        raise SystemExit("Unsupported gold_species.json format")

    db = json.loads((args.site / "data.js").read_bytes()[14:])
    html = (args.site / "index.html").read_text(encoding="utf-8")
    ko = json.loads(re.search(r'id="koreanNames2026">(.*?)</script>', html, re.S)[1])
    pub = dict(json.loads(re.search(r'id="publicStatuses">(.*?)</script>', html)[1]))

    by_query: dict[str, list[dict]] = {}
    for entry in db["names"].values():
        by_query.setdefault(entry["query"], []).append(entry)

    failures = []
    checked_manual = 0
    for item in gold["species"]:
        sp = item["canonical"]
        if item.get("manual_algaebase_checked"):
            checked_manual += 1
        actual_ko = ko[sp][0] if sp in ko else None
        if actual_ko != item["korean"]:
            failures.append(f"{sp}: Korean name mismatch (expected={item['korean']}, actual={actual_ko})")

        if item["expected_status"] == "active":
            rows = by_query.get(sp)
            if not rows:
                failures.append(f"{sp}: expected active in data.js, not found")
                continue
            groups = {r["group"] for r in rows}
            if groups != {item["group"]}:
                failures.append(f"{sp}: group mismatch (expected={item['group']}, actual={groups})")
            if item["former"]:
                formers = {r.get("former") or "" for r in rows}
                aliases = {a for r in rows for a in r.get("aliases", [])}
                if item["former"] not in formers and item["former"] not in aliases:
                    failures.append(f"{sp}: expected former name {item['former']} not linked")
        else:
            if pub.get(sp) != item["expected_status"]:
                failures.append(
                    f"{sp}: status mismatch (expected={item['expected_status']}, actual={pub.get(sp)})"
                )

    if failures:
        for msg in failures:
            print("FAIL:", msg)
        raise SystemExit(1)

    total = len(gold["species"])
    print(f"GOLD SPECIES CHECK PASSED: {total}/{total} species verified (AlgaeBase 수동 확인 완료: {checked_manual}/{total})")


if __name__ == "__main__":
    main()
