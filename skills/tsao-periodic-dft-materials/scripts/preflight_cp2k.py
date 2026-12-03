#!/usr/bin/env python3
"""Preflight a CP2K Quickstep input using semantic text checks."""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path


def _without_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        quote = None
        content = []
        for character in line:
            if character == quote:
                quote = None
            elif quote is None:
                if character in "#!":
                    break
                if character in "\"'":
                    quote = character
            content.append(character)
        lines.append("".join(content))
    return "\n".join(lines)


def values(text, key):
    return re.findall(r"^[ \t]*" + re.escape(key) + r"[ \t]+([^\n]+)", text, re.M | re.I)


def parse(text: str) -> dict:
    text = _without_comments(text)
    kinds = []
    for m in re.finditer(r"&KIND\s+(\S+)(.*?)&END\s+KIND", text, re.S | re.I):
        body = m.group(2)
        kinds.append(
            {
                "element": m.group(1),
                "basis_set": values(body, "BASIS_SET")[-1].strip() if values(body, "BASIS_SET") else None,
                "potential": values(body, "POTENTIAL")[-1].strip() if values(body, "POTENTIAL") else None,
            }
        )
    return {
        "run_type": values(text, "RUN_TYPE")[-1].strip() if values(text, "RUN_TYPE") else None,
        "project": values(text, "PROJECT_NAME")[-1].strip() if values(text, "PROJECT_NAME") else None,
        "cutoff": values(text, "CUTOFF")[-1].strip() if values(text, "CUTOFF") else None,
        "rel_cutoff": values(text, "REL_CUTOFF")[-1].strip() if values(text, "REL_CUTOFF") else None,
        "basis_files": [x.strip() for x in values(text, "BASIS_SET_FILE_NAME")],
        "potential_files": [x.strip() for x in values(text, "POTENTIAL_FILE_NAME")],
        "charge": values(text, "CHARGE")[-1].strip() if values(text, "CHARGE") else None,
        "multiplicity": values(text, "MULTIPLICITY")[-1].strip() if values(text, "MULTIPLICITY") else None,
        "periodic": values(text, "PERIODIC")[-1].strip() if values(text, "PERIODIC") else None,
        "poisson_solver": values(text, "POISSON_SOLVER")[-1].strip() if values(text, "POISSON_SOLVER") else None,
        "kinds": kinds,
        "has_scf": bool(re.search(r"^[ \t]*&SCF\b", text, re.M | re.I)),
        "has_cell": bool(re.search(r"^[ \t]*&CELL\b", text, re.M | re.I)),
        "has_coord": bool(re.search(r"^[ \t]*&COORD\b", text, re.M | re.I)) or bool(values(text, "COORD_FILE_NAME")),
    }


def _positive_cutoff(value) -> bool:
    # This text-only preflight does not run CP2K's expression/preprocessor
    # language. Keep the submitted unit annotation and require a resolved
    # scalar instead of treating any nonempty string as valid numeric evidence.
    if not isinstance(value, str):
        return False
    match = re.fullmatch(r"(?:\[[^\[\]\s]+\]\s*)?([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eEdD][+-]?\d+)?)", value)
    if match is None:
        return False
    number = float(match.group(1).replace("D", "E").replace("d", "e"))
    return math.isfinite(number) and number > 0.0


def validate(d):
    e = []
    w = []
    for k in ["run_type", "cutoff", "rel_cutoff"]:
        if not d.get(k):
            e.append(f"missing {k}")
    for k in ["cutoff", "rel_cutoff"]:
        if d.get(k) and not _positive_cutoff(d[k]):
            e.append(
                f"{k} must be a resolved positive finite numeric literal; expand CP2K expressions before preflight"
            )
    if not d["basis_files"]:
        e.append("missing BASIS_SET_FILE_NAME")
    if not d["potential_files"]:
        e.append("missing POTENTIAL_FILE_NAME")
    if not d["has_scf"]:
        e.append("missing &SCF")
    if not d["has_coord"]:
        e.append("missing coordinates/COORD_FILE_NAME")
    for i, k in enumerate(d["kinds"]):
        if not k["basis_set"]:
            e.append(f"KIND[{i}] missing BASIS_SET")
        if not k["potential"]:
            e.append(f"KIND[{i}] missing POTENTIAL")
    if not d["kinds"]:
        e.append("no &KIND sections")
    raw_periodic = d.get("periodic")
    periodic = "XYZ" if raw_periodic is None else str(raw_periodic).upper()
    if periodic not in {"NONE", "X", "Y", "Z", "XY", "XZ", "YZ", "XYZ"}:
        e.append("periodic must be one of NONE, X, Y, Z, XY, XZ, YZ, XYZ")
    if not d["has_cell"]:
        e.append("missing explicit &CELL; externally inferred cell geometry requires separate validation")
    if periodic in {"NONE", "X", "Y", "Z", "XY", "XZ", "YZ"} and not d.get("poisson_solver"):
        w.append("low-dimensional/nonperiodic model: make Poisson solver/electrostatics explicit")
    if d.get("multiplicity") not in (None, "1") and d.get("charge") is None:
        w.append("open-shell CP2K input lacks explicit CHARGE")
    return e, w


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    a = ap.parse_args()
    try:
        d = parse(a.input.read_text(encoding="utf-8"))
        e, w = validate(d)
    except (OSError, UnicodeError, ValueError) as exc:
        d = {}
        e = [f"CP2K input read failed: {exc}"]
        w = []
    print(json.dumps({"ok": not e, "errors": e, "warnings": w, "parsed": d}, indent=2))
    return 0 if not e else 1


if __name__ == "__main__":
    raise SystemExit(main())
