#!/usr/bin/env python3
"""Select a deterministic uncertainty-ranked active-learning batch with bounded memory."""

from __future__ import annotations

import argparse
import csv
import heapq
import json
import math
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

RankingKey = tuple[float, str, str]
Candidate = tuple[RankingKey, dict[str, str]]


def ranking_key(row: Mapping[str, str], uncertainty: str, group: str) -> tuple[RankingKey, object]:
    raw_score = row.get(uncertainty)
    if raw_score is None:
        raise ValueError(f"missing uncertainty column {uncertainty}")
    try:
        score = float(raw_score)
    except ValueError as exc:
        raise ValueError(f"invalid uncertainty value {raw_score!r}") from exc
    if not math.isfinite(score) or score < 0:
        raise ValueError("uncertainty values must be finite and non-negative")
    sample_id = row.get("sample_id", "").strip()
    selection_group = row.get(group, sample_id).strip()
    if not selection_group:
        raise ValueError(f"candidate requires a nonempty {group} or a sample_id when that column is absent")
    return (-score, selection_group, sample_id), selection_group


def select_candidates(
    rows: Iterable[Mapping[str, str]],
    batch_size: int,
    uncertainty: str = "uncertainty",
    group: str = "parent_id",
) -> tuple[list[dict[str, str]], int]:
    """Retain only the best row per group, then take the globally best batch."""

    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("batch_size must be positive")
    best_by_group: dict[object, Candidate] = {}
    row_count = 0
    for raw in rows:
        row_count += 1
        row = raw if isinstance(raw, dict) else dict(raw)
        if None in row or None in row.values():
            raise ValueError(f"candidate row {row_count} does not match the CSV header")
        key, selection_group = ranking_key(row, uncertainty, group)
        current = best_by_group.get(selection_group)
        if current is None or key < current[0]:
            best_by_group[selection_group] = (key, row)
    if row_count == 0:
        raise ValueError("candidate pool is empty")
    selected = heapq.nsmallest(batch_size, best_by_group.values(), key=lambda item: item[0])
    return [row for _, row in selected], row_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    parser.add_argument("--batch-size", type=int, required=True)
    parser.add_argument("--uncertainty", default="uncertainty")
    parser.add_argument("--group", default="parent_id")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    staged: Path | None = None
    try:
        if (
            args.out.is_symlink()
            or args.out.resolve() == args.pool.resolve()
            or (args.out.exists() and args.out.samefile(args.pool))
        ):
            raise ValueError("batch output must not be a symlink or replace the candidate pool")
        with args.pool.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if reader.fieldnames is None:
                raise ValueError("candidate pool is missing a CSV header")
            fieldnames = list(reader.fieldnames)
            if any(not name.strip() for name in fieldnames) or len(set(fieldnames)) != len(fieldnames):
                raise ValueError("candidate pool requires unique nonempty CSV headers")
            selected, row_count = select_candidates(reader, args.batch_size, args.uncertainty, args.group)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", newline="", encoding="utf-8", dir=args.out.parent, prefix=".batch-", suffix=".tmp", delete=False
        ) as output:
            staged = Path(output.name)
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(selected)
        os.replace(staged, args.out)
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        if staged is not None:
            staged.unlink(missing_ok=True)
        print(json.dumps({"ok": False, "errors": [str(exc)]}, indent=2))
        return 1
    print(f"selected {len(selected)} candidates from distinct groups across {row_count} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
