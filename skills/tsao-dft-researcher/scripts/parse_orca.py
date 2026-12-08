#!/usr/bin/env python3
"""Parse ORCA output and optional .engrad using an explicit task contract."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

_PATH = Path(__file__).parent / "_shared" / "orca_output.py"
if not _PATH.is_file():
    _PATH = Path(__file__).resolve().parents[2] / "tsao-dft-hpc-provenance/scripts/orca_output.py"
_SPEC = importlib.util.spec_from_file_location("tsao_orca_output", _PATH)
if _SPEC is None or _SPEC.loader is None:
    raise RuntimeError(f"cannot load {_PATH}")
_CORE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CORE)


def parse(path: Path, *, task: str = "auto", engrad_path: Path | None = None) -> dict[str, Any]:
    return _CORE.parse(path, task=task, engrad_path=engrad_path)


def parse_engrad(path: Path) -> dict[str, Any]:
    return _CORE.parse_engrad(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--task", default="auto", choices=["auto", "sp", "opt", "freq", "optfreq", "engrad"])
    parser.add_argument("--engrad", type=Path)
    parser.add_argument("--json", action="store_true", help="explicit JSON mode (JSON is also the default)")
    args = parser.parse_args()
    result = parse(args.output, task=args.task, engrad_path=args.engrad)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result["parser_accepted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
