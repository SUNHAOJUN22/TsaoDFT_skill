#!/usr/bin/env python3
"""Validate a bounded, single-job ORCA Cartesian molecular input subset.

This adapter covers explicitly named HF/DFT methods, all-electron H--Kr basis
sets, inline XYZ or a contained XYZ file, and selected resource/iteration
settings. Unsupported ORCA syntax is rejected as outside this adapter's scope;
that does not mean the syntax is invalid in ORCA. No engine is started here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shlex
from pathlib import Path, PurePosixPath
from typing import Any

MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_ATOMS = 100_000
MAX_INTEGER = 2**31 - 1
SCOPE = "orca-single-job-cartesian-all-electron-h-kr-v1"
ELEMENTS = [
    "H",
    "He",
    "Li",
    "Be",
    "B",
    "C",
    "N",
    "O",
    "F",
    "Ne",
    "Na",
    "Mg",
    "Al",
    "Si",
    "P",
    "S",
    "Cl",
    "Ar",
    "K",
    "Ca",
    "Sc",
    "Ti",
    "V",
    "Cr",
    "Mn",
    "Fe",
    "Co",
    "Ni",
    "Cu",
    "Zn",
    "Ga",
    "Ge",
    "As",
    "Se",
    "Br",
    "Kr",
    "Rb",
    "Sr",
    "Y",
    "Zr",
    "Nb",
    "Mo",
    "Tc",
    "Ru",
    "Rh",
    "Pd",
    "Ag",
    "Cd",
    "In",
    "Sn",
    "Sb",
    "Te",
    "I",
    "Xe",
    "Cs",
    "Ba",
    "La",
    "Ce",
    "Pr",
    "Nd",
    "Pm",
    "Sm",
    "Eu",
    "Gd",
    "Tb",
    "Dy",
    "Ho",
    "Er",
    "Tm",
    "Yb",
    "Lu",
    "Hf",
    "Ta",
    "W",
    "Re",
    "Os",
    "Ir",
    "Pt",
    "Au",
    "Hg",
    "Tl",
    "Pb",
    "Bi",
    "Po",
    "At",
    "Rn",
    "Fr",
    "Ra",
    "Ac",
    "Th",
    "Pa",
    "U",
    "Np",
    "Pu",
    "Am",
    "Cm",
    "Bk",
    "Cf",
    "Es",
    "Fm",
    "Md",
    "No",
    "Lr",
    "Rf",
    "Db",
    "Sg",
    "Bh",
    "Hs",
    "Mt",
    "Ds",
    "Rg",
    "Cn",
    "Nh",
    "Fl",
    "Mc",
    "Lv",
    "Ts",
    "Og",
]
ATOMIC_NUMBERS = {symbol.lower(): index for index, symbol in enumerate(ELEMENTS, 1)}
METHODS = {"hf", "rhf", "uhf", "b3lyp", "pbe", "pbe0", "bp86", "tpss", "tpssh"}
BASES = {"def2-svp", "def2-tzvp", "def2-tzvpp", "def2-qzvp", "def2-qzvpp"}
AUXILIARY_BASES = {"def2/j", "def2/jk"}
REFERENCE_KEYWORDS = {"rhf", "uhf", "rks", "uks"}
SCF_KEYWORDS = {"normalscf", "tightscf", "verytightscf"}
GRID_KEYWORDS = {"defgrid1", "defgrid2", "defgrid3"}
TASK_KEYWORDS = {"sp", "opt", "tightopt", "freq", "engrad"}
OTHER_KEYWORDS = {
    "rijcosx",
    "rijonx",
    "nori",
    "noautostart",
    "nosym",
    "slowconv",
    "veryslowconv",
    "d3bj",
    "d4",
}
INTEGER_RE = re.compile(r"[+-]?\d+\Z")
SOLVENT_RE = re.compile(r"(cpcm|smd)\(([a-z0-9_,+-]+)\)\Z", re.I)
PAL_ALIASES = {f"pal{count}" for count in (*range(2, 9), 16, 32, 64)}


def _commentless(line: str) -> str:
    """Remove ORCA #comments#, retaining active text after a closing #.

    An unmatched # comments to the line end; # inside a quoted filename is
    literal. Spaces keep tokens on either side of a comment from merging.
    """
    quote: str | None = None
    comment = False
    output: list[str] = []
    for character in line:
        if comment:
            if character == "#":
                comment = False
                output.append(" ")
            continue
        if character in {"'", '"'}:
            quote = None if quote == character else character if quote is None else quote
        if character == "#" and quote is None:
            comment = True
            output.append(" ")
        else:
            output.append(character)
    return "".join(output).strip()


def _integer(token: str, label: str, errors: list[str], minimum: int = 1) -> int | None:
    if INTEGER_RE.fullmatch(token) is None or len(token.lstrip("+-")) > 10:
        errors.append(f"{label} must be an integer in [{minimum}, {MAX_INTEGER}]")
        return None
    value = int(token)
    if value < minimum or value > MAX_INTEGER:
        errors.append(f"{label} must be an integer in [{minimum}, {MAX_INTEGER}]")
        return None
    return value


def _number(token: str, label: str, errors: list[str]) -> float | None:
    try:
        value = float(token.replace("D", "E").replace("d", "e"))
    except ValueError:
        value = float("nan")
    if not math.isfinite(value):
        errors.append(f"{label} must be finite numeric")
        return None
    return value


def _read_source(path: Path, errors: list[str]) -> tuple[str | None, dict[str, Any]]:
    source: dict[str, Any] = {"path": str(path), "sha256": None, "size_bytes": None, "complete": False}
    try:
        if not path.is_file():
            raise OSError("source must be an existing regular file")
        with path.open("rb") as stream:
            raw = stream.read(MAX_INPUT_BYTES + 1)
        source["size_bytes"] = len(raw)
        if len(raw) > MAX_INPUT_BYTES:
            errors.append(f"{path.name}: input exceeds {MAX_INPUT_BYTES} bytes")
            return None, source
        source["sha256"] = hashlib.sha256(raw).hexdigest()
        source["complete"] = True
        text = raw.decode("utf-8")
        if "\x00" in text:
            errors.append(f"{path.name}: NUL bytes are not supported")
            return None, source
        return text, source
    except (OSError, UnicodeError) as exc:
        errors.append(f"cannot read {path.name}: {exc}")
        return None, source


def _atoms(rows: list[str], errors: list[str]) -> list[dict[str, Any]]:
    atoms: list[dict[str, Any]] = []
    seen: set[tuple[float, float, float]] = set()
    if not rows:
        errors.append("geometry must contain at least one atom")
    if len(rows) > MAX_ATOMS:
        errors.append(f"geometry exceeds {MAX_ATOMS} atoms")
        return atoms
    for index, row in enumerate(rows, 1):
        parts = row.split()
        if len(parts) != 4:
            errors.append(f"atom {index}: only element and three Cartesian coordinates are supported")
            continue
        number = ATOMIC_NUMBERS.get(parts[0].lower())
        if number is None:
            errors.append(f"atom {index}: unknown element or unsupported ghost/fragment syntax")
            continue
        coordinates = [_number(value, f"atom {index} coordinate", errors) for value in parts[1:]]
        complete = [value for value in coordinates if value is not None]
        if len(complete) != 3:
            continue
        xyz = (complete[0], complete[1], complete[2])
        if xyz in seen:
            errors.append(f"atom {index}: coincident Cartesian coordinates")
        seen.add(xyz)
        atoms.append({"element": ELEMENTS[number - 1], "atomic_number": number, "xyz_angstrom": list(xyz)})
    return atoms


def _xyzfile(filename: str, directory: Path, errors: list[str]) -> tuple[list[str], dict[str, Any] | None]:
    # One portable spelling avoids Windows drive, UNC and shell interpretation.
    relative = PurePosixPath(filename)
    if (
        not filename
        or relative.is_absolute()
        or ".." in relative.parts
        or any(character in filename for character in "\\:$`<>|;&\n\r")
    ):
        errors.append("xyzfile must be a contained, portable relative path")
        return [], None
    try:
        root = directory.resolve()
        resolved = (root / filename).resolve()
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        errors.append("xyzfile path or symlink escapes the input directory")
        return [], None
    text, source = _read_source(resolved, errors)
    source["relative_path"] = filename
    if text is None:
        return [], source
    lines = text.splitlines()
    if len(lines) < 2:
        errors.append("xyzfile requires atom count and comment lines")
        return [], source
    count = _integer(lines[0].strip(), "xyzfile atom count", errors)
    rows = [line.strip() for line in lines[2:] if line.strip()]
    if count != len(rows):
        errors.append("xyzfile atom count does not equal coordinate rows")
    return rows, source


def _block(lines: list[str], index: int, errors: list[str]) -> tuple[list[str], int]:
    words = lines[index].split()
    start = index
    index += 1
    while "end" not in [word.lower() for word in words[1:]] and index < len(lines):
        if lines[index].startswith(("%", "!", "*", "$")):
            break
        words.extend(lines[index].split())
        index += 1
    ending = next((i for i, word in enumerate(words[1:], 1) if word.lower() == "end"), None)
    if ending is None:
        errors.append(f"{words[0]} block at line {start + 1} has no end")
        return words, index
    if ending != len(words) - 1:
        errors.append(f"{words[0]} has unsupported tokens after end")
    return words[:ending], index


def _keywords(parsed: dict[str, Any], errors: list[str], warnings: list[str]) -> None:
    words = [word.lower() for word in parsed["keywords"]]
    if not words:
        errors.append("missing ! method/basis keyword line")
    methods = [word for word in words if word in METHODS]
    # RHF/UHF together with HF or a DFT functional selects the reference, not a second method.
    method_names = [word for word in methods if word not in {"rhf", "uhf"}]
    if not method_names and len(methods) == 1:
        method_names = ["hf"]
    if len(method_names) != 1:
        errors.append("exactly one explicitly supported electronic method is required")
    parsed["method"] = method_names[0] if len(method_names) == 1 else None
    bases = [word for word in words if word in BASES]
    if len(bases) != 1:
        errors.append("exactly one explicitly supported orbital basis is required")
    parsed["basis"] = bases[0] if len(bases) == 1 else None
    for group, label in (
        (REFERENCE_KEYWORDS, "wavefunction reference"),
        (SCF_KEYWORDS, "SCF tolerance"),
        (GRID_KEYWORDS, "integration grid"),
        ({"cpcm", "smd"}, "solvation"),
    ):
        selected = [word for word in words if word in group]
        if len(selected) > 1:
            errors.append(f"duplicate or conflicting {label} keywords")
    references = [word for word in words if word in REFERENCE_KEYWORDS]
    reference = references[0] if len(references) == 1 else None
    parsed["reference_keyword"] = reference
    # ORCA uses RHF/RKS and UHF/UKS as reference aliases; the explicitly named
    # electronic method determines whether the canonical reference is HF/KS.
    aliases = {"rks": "rhf", "uks": "uhf"} if parsed["method"] == "hf" else {"rhf": "rks", "uhf": "uks"}
    parsed["reference"] = aliases.get(reference, reference) if reference is not None else None
    tasks = [word for word in words if word in TASK_KEYWORDS]
    if len(tasks) != len(set(tasks)):
        errors.append("duplicate task keyword")
    choices = set(tasks)
    task_names = {
        frozenset({"sp"}): "SP",
        frozenset({"opt"}): "Opt",
        frozenset({"freq"}): "Freq",
        frozenset({"opt", "freq"}): "OptFreq",
        frozenset({"tightopt", "freq"}): "OptFreq",
        frozenset({"tightopt"}): "Opt",
        frozenset({"engrad"}): "EnGrad",
    }
    parsed["task"] = task_names.get(frozenset(choices))
    if parsed["task"] is None:
        errors.append("explicit supported task required: SP, Opt, Freq, Opt Freq or EnGrad")
    solvents = [match for word in words if (match := SOLVENT_RE.fullmatch(word))]
    if len(solvents) > 1:
        errors.append("duplicate or conflicting solvation keywords")
    parsed["solvation"] = (
        {"model": solvents[0].group(1).upper(), "solvent": solvents[0].group(2)} if len(solvents) == 1 else None
    )
    if "rijcosx" in words and "def2/j" not in words:
        errors.append("this adapter requires explicit def2/J for RIJCOSX")
    if "nori" in words and any(word in {"rijcosx", "rijonx"} for word in words):
        errors.append("NoRI conflicts with an explicit RI approximation")
    if "d3bj" in words and "d4" in words:
        errors.append("multiple dispersion corrections are outside the adapter scope")
    allowed = METHODS | BASES | AUXILIARY_BASES | REFERENCE_KEYWORDS | SCF_KEYWORDS | GRID_KEYWORDS
    allowed |= TASK_KEYWORDS | OTHER_KEYWORDS
    pal: list[int] = []
    for word in words:
        if word in allowed or SOLVENT_RE.fullmatch(word):
            continue
        if re.fullmatch(r"pal\d+", word):
            if word not in PAL_ALIASES:
                errors.append("unsupported PAL alias: use PAL2--PAL8/PAL16/PAL32/PAL64 or %pal nprocs N end")
                continue
            value = _integer(word[3:], "PAL worker count", errors)
            if value is not None:
                pal.append(value)
            continue
        errors.append(f"unsupported keyword in this adapter scope: {word}")
    if pal:
        if len(pal) > 1 or parsed["nprocs_source"] == "%pal":
            errors.append("duplicate or conflicting PALn and/or %pal worker declarations")
        else:
            parsed["nprocs"] = pal[0]
            parsed["nprocs_source"] = "PALn"
    if parsed["task"] == "Freq":
        warnings.append("standalone frequency requires a method-matched optimized parent geometry")


def preflight(path: Path, *, available_memory_mb: float | None = None) -> dict[str, Any]:
    """Return input observations and errors; never select missing scientific settings."""
    path = Path(path)
    errors: list[str] = []
    warnings: list[str] = []
    text, source = _read_source(path, errors)
    parsed: dict[str, Any] = {
        "keywords": [],
        "method": None,
        "basis": None,
        "task": None,
        "charge": None,
        "multiplicity": None,
        "atoms": [],
        "atom_count": 0,
        "coordinate_unit": "angstrom",
        "geometry_source": None,
        "nprocs": 1,
        "nprocs_source": "serial_default",
        "maxcore_mb_per_process": None,
        "total_requested_memory_mb": None,
        "electron_count_all_electron": None,
        "blocks": {},
    }
    dependencies: list[dict[str, Any]] = []
    if text is not None:
        lines = [_commentless(line) for line in text.splitlines()]
        index = 0
        geometries = 0
        coordinate_rows: list[str] = []
        seen_blocks: set[str] = set()
        while index < len(lines):
            line = lines[index]
            index += 1
            if not line:
                continue
            if line.startswith("!"):
                parsed["keywords"].extend(line[1:].split())
                continue
            if line.startswith("%"):
                name = line.split()[0].lower()
                if name in seen_blocks:
                    errors.append(f"duplicate block/directive {name}")
                seen_blocks.add(name)
                if name == "%maxcore":
                    words = line.split()
                    if len(words) != 2:
                        errors.append("%maxcore requires one integer MB value")
                    else:
                        parsed["maxcore_mb_per_process"] = _integer(words[1], "%maxcore", errors)
                    continue
                words, index = _block(lines, index - 1, errors)
                if name not in {"%pal", "%scf", "%geom", "%freq"}:
                    errors.append(f"unsupported block in this adapter scope: {name}")
                    continue
                option = "nprocs" if name == "%pal" else "temp" if name == "%freq" else "maxiter"
                if len(words) != 3 or words[1].lower() != option:
                    errors.append(f"{name} supports only {option} VALUE end in this adapter")
                    continue
                value: float | int | None
                if name == "%freq":
                    value = _number(words[2], "%freq Temp", errors)
                    if value is not None and value <= 0:
                        errors.append("%freq Temp must be positive kelvin")
                        value = None
                else:
                    value = _integer(words[2], f"{name} {option}", errors)
                parsed["blocks"][name[1:]] = {option: value}
                if name == "%pal":
                    parsed["nprocs"] = value
                    parsed["nprocs_source"] = "%pal"
                continue
            if line.startswith("*"):
                geometries += 1
                if geometries > 1:
                    errors.append("only one geometry/job is supported")
                try:
                    declaration = re.sub(r"^\*(xyzfile|xyz)\b", r"* \1", line, flags=re.I)
                    words = shlex.split(declaration, posix=True)
                except ValueError:
                    errors.append("unterminated quote in geometry declaration")
                    continue
                mode = words[1].lower() if len(words) > 1 else ""
                expected = 5 if mode == "xyzfile" else 4
                if mode not in {"xyz", "xyzfile"} or len(words) != expected or words[0] != "*":
                    errors.append("supported geometry declaration is * xyz Q M or * xyzfile Q M relative.xyz")
                    continue
                parsed["charge"] = _integer(words[2], "charge", errors, minimum=-MAX_INTEGER)
                parsed["multiplicity"] = _integer(words[3], "multiplicity", errors)
                parsed["geometry_source"] = mode
                if mode == "xyzfile":
                    rows, dependency = _xyzfile(words[4], path.parent, errors)
                    coordinate_rows.extend(rows)
                    if dependency is not None:
                        dependencies.append(dependency)
                else:
                    closed = False
                    while index < len(lines):
                        row = lines[index]
                        index += 1
                        if row == "*":
                            closed = True
                            break
                        if row:
                            coordinate_rows.append(row)
                    if not closed:
                        errors.append("inline xyz geometry is missing its closing *")
                continue
            errors.append(
                f"unsupported input line {index}: includes, compound jobs and executable directives are not supported"
            )
        if geometries == 0:
            errors.append("missing Cartesian geometry declaration")
        parsed["atoms"] = _atoms(coordinate_rows, errors)
        parsed["atom_count"] = len(parsed["atoms"])
        _keywords(parsed, errors, warnings)
        heavy = any(atom["atomic_number"] > 36 for atom in parsed["atoms"])
        if heavy:
            errors.append("ECP/heavy-element qualification pending: this adapter accepts all-electron H--Kr only")
        elif parsed["atoms"] and parsed["charge"] is not None:
            electrons = sum(atom["atomic_number"] for atom in parsed["atoms"]) - parsed["charge"]
            parsed["electron_count_all_electron"] = electrons
            multiplicity = parsed["multiplicity"]
            if electrons < 1:
                errors.append("all-electron count must be positive in this adapter scope")
            elif multiplicity is not None and (
                multiplicity > electrons + 1 or (electrons - (multiplicity - 1)) % 2 != 0
            ):
                errors.append("charge/multiplicity is inconsistent with the all-electron count")
        if parsed["multiplicity"] is not None and parsed["multiplicity"] > 1:
            warnings.append("open-shell input requires spin-contamination/state assessment after execution")
            if parsed.get("reference") in {"rhf", "rks"}:
                errors.append("closed-shell RHF/RKS reference conflicts with multiplicity > 1")
        if "%geom" in seen_blocks and parsed["task"] not in {"Opt", "OptFreq"}:
            errors.append("%geom settings require an Opt or OptFreq task")
        if "%freq" in seen_blocks and parsed["task"] not in {"Freq", "OptFreq"}:
            errors.append("%freq settings require a Freq or OptFreq task")
    maxcore = parsed["maxcore_mb_per_process"]
    nprocs = parsed["nprocs"]
    if maxcore is None:
        errors.append("explicit %maxcore MB is required by this bounded-resource adapter")
    if maxcore is not None and nprocs is not None:
        parsed["total_requested_memory_mb"] = maxcore * nprocs
    if available_memory_mb is not None:
        try:
            memory = float(available_memory_mb)
        except (TypeError, ValueError, OverflowError):
            memory = float("nan")
        if isinstance(available_memory_mb, bool) or not math.isfinite(memory) or memory <= 0:
            errors.append("available_memory_mb must be finite and positive")
        elif parsed["total_requested_memory_mb"] is not None and parsed["total_requested_memory_mb"] > 0.75 * memory:
            errors.append("%maxcore multiplied by nprocs exceeds 75% of available memory MB")
    else:
        warnings.append("available memory not supplied; the 75% total-memory check was not performed")
    return {
        "schema_version": "1.0",
        "engine": "orca",
        "scope": SCOPE,
        "ok": not errors,
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "parsed": parsed,
        "source": source,
        "dependencies": dependencies,
        "scientific_acceptance": "EXTERNAL_HOLD",
        "execution_performed": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--available-memory-mb", type=float)
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args()
    report = preflight(args.input, available_memory_mb=args.available_memory_mb)
    if args.json_output:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print("PASS" if report["ok"] else "FAIL")
        for severity in ("errors", "warnings"):
            for message in report[severity]:
                print(f"{severity.upper()}: {message}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
