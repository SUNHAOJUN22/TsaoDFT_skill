"""Bounded ORCA 5/6 selected-field parsing; no execution or scientific approval.

The final invocation alone supplies observations. Echoed input is not output
evidence. Compound/$new_job calculations are deliberately outside this adapter.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PARSER_VERSION = "1.1"
HARTREE_TO_EV = 27.211386245988
BOHR_TO_ANGSTROM = 0.529177210903
MAX_LINE_BYTES = 1024 * 1024
MAX_ARTIFACT_BYTES = 1024 * 1024 * 1024
MAX_ATOMS = 100000
MAX_JOBS = 10000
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
ECHO_RE = re.compile(r"^\s*\|\s*\d+>\s?(.*)$")
BANNER_RE = re.compile(r"^\s*\*\s*O\s+R\s+C\s+A\s*\*\s*$")
VERSION_RE = re.compile(r"^\s*Program Version\s+(\d+\.\d+(?:\.\d+)?(?:-[a-z0-9.]+)?)(?:\s|$)", re.I)
SCF_RE = re.compile(r"^\s*\**\s*SCF CONVERGED AFTER\s+(\d+)\s+CYCLES\s*\**\s*$", re.I)
SCF_START_RE = re.compile(r"^\s*(?:SCF ITERATIONS|[-*]+\s*S-C-F\s*[-*]+)\s*$", re.I)
ENERGY_RE = re.compile(r"^\s*FINAL SINGLE POINT ENERGY\b(.*)$")
NUMBER_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[EeDd][+-]?[0-9]+)?")
FREQUENCY_RE = re.compile(r"^\s*(\d+):\s+(\S+)\s+cm(?:\*\*|\^)-1(?:\s.*)?$")
COORDINATE_RE = re.compile(r"^\s*([A-Z][a-z]?)\s+(\S+)\s+(\S+)\s+(\S+)\s*$")
ATOM_RE = re.compile(r"^\s*Number of atoms\s*(?:\.\.+|:)?\s+(\d+)\s*$", re.I)
SPIN_RE = re.compile(r"^\s*Expectation value of <S\*\*2>\s*:\s*(\S+)\s*$")
IDEAL_SPIN_RE = re.compile(r"^\s*Ideal value S\*\(S\+1\) for S=[^:]+:\s*(\S+)\s*$")
TIME_RE = re.compile(r"^\s*TOTAL RUN TIME:\s*(\d+) days\s*(\d+) hours\s*(\d+) minutes\s*(\d+) seconds\s*(\d+) msec\s*$")
# Observed in IT4Innovations' primary ORCA 6.0.0 runtime log:
# https://docs.it4i.cz/en/docs/software/chemistry/orca
MPI_COUNT_RE = re.compile(r"^\s*\**\s*Program running with\s+(\d+)\s+parallel MPI-processes\s*\**\s*$", re.I)
PAL_ALIASES = {f"pal{count}" for count in (*range(2, 9), 16, 32, 64)}
SUPPORTED_ECHO_KEYWORDS = {
    "hf",
    "rhf",
    "uhf",
    "rks",
    "uks",
    "b3lyp",
    "pbe",
    "pbe0",
    "bp86",
    "tpss",
    "tpssh",
    "def2-svp",
    "def2-tzvp",
    "def2-tzvpp",
    "def2-qzvp",
    "def2-qzvpp",
    "def2/j",
    "def2/jk",
    "normalscf",
    "tightscf",
    "verytightscf",
    "defgrid1",
    "defgrid2",
    "defgrid3",
    "sp",
    "opt",
    "tightopt",
    "freq",
    "engrad",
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
ECHO_SOLVENT_RE = re.compile(r"(?:cpcm|smd)\([a-z0-9_,+-]+\)\Z", re.I)


def _commentless(line: str) -> str:
    """ORCA paired #comments#; retain active tails and quoted literal #."""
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


def _number(token: str, factor: float = 1.0) -> float:
    if not NUMBER_RE.fullmatch(token):
        raise ValueError("malformed numerical observation")
    normalized = token.replace("D", "E").replace("d", "e")
    try:
        precise = Decimal(normalized)
        value = float(normalized)
    except (ValueError, InvalidOperation) as exc:
        raise ValueError("malformed numerical observation") from exc
    if not precise.is_finite() or not math.isfinite(value) or (precise != 0 and value == 0):
        raise ValueError("numerical observation exceeds the finite range")
    converted = value * factor
    if not math.isfinite(converted) or (value != 0 and converted == 0):
        raise ValueError("unit conversion exceeds the finite range")
    return converted


def _source() -> dict[str, Any]:
    return {"source_sha256": None, "source_bytes": 0, "source_lines": 0, "source_complete": False, "errors": []}


def _lines(path: Path, source: dict[str, Any]):
    """Hash precisely the bytes consumed; partial hashes never certify a source."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            while raw := handle.readline(MAX_LINE_BYTES + 1):
                if len(raw) > MAX_LINE_BYTES or source["source_bytes"] + len(raw) > MAX_ARTIFACT_BYTES:
                    source["errors"].append("PARSER_RESOURCE_LIMIT")
                    break
                offset = source["source_bytes"]
                source["source_bytes"] += len(raw)
                source["source_lines"] += 1
                digest.update(raw)
                yield source["source_lines"], offset, raw.decode("utf-8", errors="strict").rstrip("\r\n")
            else:
                after = os.fstat(handle.fileno())
                current = path.stat()
                identities = {
                    (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns) for item in (before, after, current)
                }
                if len(identities) != 1 or source["source_bytes"] != after.st_size:
                    source["errors"].append("SOURCE_CHANGED_DURING_READ")
                else:
                    source["source_complete"] = True
    except (OSError, UnicodeError) as exc:
        source["errors"].append(f"SOURCE_READ_ERROR:{type(exc).__name__}")
    source["source_sha256"] = digest.hexdigest() if source["source_bytes"] else None
    if not source["source_bytes"]:
        source["errors"].append("SOURCE_EMPTY_OR_MISSING")


def _fresh(path: Path, line: int, offset: int) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "engine": "orca",
        "engine_version": None,
        "parser_version": PARSER_VERSION,
        "source_artifact": {"path": path.name, "sha256": None},
        "normal_termination": False,
        "fatal_marker": None,
        "fatal_markers": [],
        "scf_failure_observed": False,
        "geometry_failure_observed": False,
        "infrastructure_failures": [],
        "observed_mpi_processes": None,
        "electronic_converged": False,
        "geometry_converged": None,
        "parser_accepted": False,
        "parser_acceptance_reasons": [],
        "energy": {"value": None, "unit": "eV"},
        "forces": {"values": None, "unit": "eV/angstrom"},
        "stress": {"values": None, "unit": "GPa"},
        "scf_iterations": None,
        "elapsed_time_s": None,
        "warnings": [],
        "failed_stage": None,
        "scientific_acceptance": "PENDING",
        "job_index": 1,
        "job_count": 1,
        "job_start_line": line,
        "job_start_byte": offset,
        "energy_hartree": None,
        "atom_count": None,
        "frequency_cm1": None,
        "frequency_complete": False,
        "negative_frequencies_cm1": [],
        "imaginary_frequencies_cm1": [],
        "imaginary_threshold_cm1": -20.0,
        "spin_squared": None,
        "ideal_spin_squared": None,
        "final_coordinates_angstrom": None,
        "atomic_symbols": None,
        "gradients": {"values": None, "unit": "hartree/bohr"},
        "engrad": None,
        "solvation": {"cpcm_observed": False, "solvent": None, "epsilon": None, "smd_observed": False},
        "_errors": [],
        "_keywords": set(),
        "_scf_failed": False,
        "_geometry_failed": False,
        "_seen_output": False,
        "_seen_banner": False,
        "_seen_version": False,
        "_echo": False,
        "_frequency": None,
        "_coordinates": None,
        "_solvation_context": False,
        "_echo_block": None,
        "_echo_blocks_seen": set(),
    }


def _fail(job: dict[str, Any], code: str) -> None:
    code = code[:256]
    if len(job["_errors"]) >= 128:
        code = "PARSER_ERROR_COUNT_LIMIT"
    if code not in job["_errors"]:
        job["_errors"].append(code)


def _finish_echo_block(job: dict[str, Any]) -> None:
    words = job["_echo_block"]
    if words is None:
        return
    ending = next((index for index, word in enumerate(words[1:], 1) if word.lower() == "end"), None)
    if ending is None:
        return
    name = words[0].lower()
    options = {"%pal": "nprocs", "%scf": "maxiter", "%geom": "maxiter", "%freq": "temp"}
    if ending != 3 or len(words) != 4 or words[1].lower() != options.get(name):
        _fail(job, "INPUT_BLOCK_OPTION_OUTSIDE_SCOPE")
    else:
        try:
            value = _number(words[2])
            if value <= 0 or (name != "%freq" and (not value.is_integer() or value > 2**31 - 1)):
                _fail(job, "INPUT_BLOCK_VALUE_OUTSIDE_SCOPE")
        except ValueError:
            _fail(job, "INPUT_BLOCK_VALUE_OUTSIDE_SCOPE")
    job["_echo_block"] = None


def _echo_input_line(job: dict[str, Any], raw: str) -> None:
    value = _commentless(raw)
    if not value:
        return
    if job["_echo_block"] is not None:
        if value.startswith(("!", "%", "*", "$", ">")):
            _fail(job, "INPUT_BLOCK_UNCLOSED")
            job["_echo_block"] = None
        else:
            words = value.split()
            if len(job["_echo_block"]) + len(words) > 16:
                _fail(job, "INPUT_BLOCK_OPTION_OUTSIDE_SCOPE")
                job["_echo_block"] = None
            else:
                job["_echo_block"].extend(words)
                _finish_echo_block(job)
            return
    if value.startswith("!"):
        for word in value[1:].lower().split():
            if len(word) > 128 or len(job["_keywords"]) >= 128:
                _fail(job, "INPUT_KEYWORD_COUNT_OR_SIZE_LIMIT")
                return
            job["_keywords"].add(word)
            if word not in SUPPORTED_ECHO_KEYWORDS and not ECHO_SOLVENT_RE.fullmatch(word) and word not in PAL_ALIASES:
                _fail(job, f"INPUT_KEYWORD_OUTSIDE_SCOPE:{word}")
        return
    if re.search(r"(?i)(?:\$new_job\b|%compound\b)", value):
        _fail(job, "UNSUPPORTED_COMPOUND_OR_NEW_JOB")
    if value.startswith(("$", ">")):
        _fail(job, "INPUT_DIRECTIVE_OUTSIDE_SCOPE")
    if value.startswith("%"):
        words = value.split()
        name = words[0].lower()
        if name in job["_echo_blocks_seen"]:
            _fail(job, "DUPLICATE_INPUT_BLOCK")
        if len(job["_echo_blocks_seen"]) >= 16:
            _fail(job, "INPUT_BLOCK_COUNT_LIMIT")
            return
        job["_echo_blocks_seen"].add(name)
        if name == "%maxcore":
            if len(words) != 2 or not re.fullmatch(r"[+]?\d{1,10}", words[1]) or not 0 < int(words[1]) <= 2**31 - 1:
                _fail(job, "INPUT_BLOCK_VALUE_OUTSIDE_SCOPE")
        elif name in {"%pal", "%scf", "%geom", "%freq"}:
            job["_echo_block"] = words
            _finish_echo_block(job)
        else:
            _fail(job, f"INPUT_BLOCK_OUTSIDE_SCOPE:{name}")


def _close_coordinates(job: dict[str, Any]) -> None:
    rows = job["_coordinates"]
    if rows is None:
        return
    job["_coordinates"] = None
    count = job["atom_count"]
    if not rows or (count is not None and len(rows) != count):
        _fail(job, "FINAL_COORDINATE_BLOCK_INCOMPLETE")
        return
    if count is None:
        job["atom_count"] = len(rows)
    job["atomic_symbols"] = [symbol for symbol, _ in rows]
    job["final_coordinates_angstrom"] = [coords for _, coords in rows]


def _close_frequencies(job: dict[str, Any]) -> None:
    block = job["_frequency"]
    if block is None:
        return
    job["_frequency"] = None
    count = job["atom_count"]
    if count is None or len(block) != 3 * count:
        _fail(job, "FREQUENCY_BLOCK_INCOMPLETE")
        return
    job["frequency_cm1"] = block
    job["frequency_complete"] = True


def _observe(job: dict[str, Any], text: str) -> None:
    stripped = text.strip()
    upper = stripped.upper()
    if stripped.startswith("#"):
        return
    if upper == "INPUT FILE":
        job["_echo"] = True
        return
    # ORCA 5/6 prints the delimiter as a numbered line in the input echo.
    # Only an entire decorated marker may close it, never a quoted/commented one.
    echo = ECHO_RE.match(text)
    if (echo and echo.group(1).strip() == "****END OF INPUT****") or (
        not echo and stripped.strip("*").strip() == "END OF INPUT"
    ):
        if job["_echo_block"] is not None:
            _fail(job, "INPUT_BLOCK_UNCLOSED")
            job["_echo_block"] = None
        job["_echo"] = False
        return
    if echo:
        _echo_input_line(job, echo.group(1))
        return
    if job["_echo"]:
        return
    if re.search(r"(?i)^\s*(?:\$new_job\b|%compound\b|JOB NUMBER\s+\d+)", text):
        _fail(job, "UNSUPPORTED_COMPOUND_OR_NEW_JOB")
    if upper == "CPCM SOLVATION MODEL":
        job["solvation"] = {"cpcm_observed": True, "solvent": None, "epsilon": None, "smd_observed": False}
        job["_solvation_context"] = True
    if job["_solvation_context"]:
        if match := re.fullmatch(r"\s*Solvent:\s*(?:\.\.\.\s*)?(.+?)\s*", text, re.I):
            job["solvation"]["solvent"] = match.group(1)
        if match := re.fullmatch(r"\s*Epsilon\s*(?:\.\.\.|:)\s*(\S+)\s*", text, re.I):
            epsilon = _number(match.group(1))
            if epsilon <= 0:
                _fail(job, "INVALID_SOLVENT_DIELECTRIC")
            else:
                job["solvation"]["epsilon"] = epsilon
        if upper == "SMD-CDS SOLVENT DESCRIPTORS:":
            job["solvation"]["smd_observed"] = True
    infrastructure = None
    if "MPI_ABORT" in upper or "ORTE_ERROR_LOG" in upper:
        infrastructure = "MPI_RUNTIME_ERROR"
    elif re.search(
        r"(?:LICENSE|LICENCE).*(?:ERROR|FAILED|FAILURE|EXPIRED|DENIED|NOT FOUND|UNAVAILABLE)", upper
    ) or re.search(r"(?:ERROR|FAILED|FAILURE).*(?:LICENSE|LICENCE)", upper):
        infrastructure = "LICENSE_ERROR"
    elif any(marker in upper for marker in ("OUT OF MEMORY", "CANNOT ALLOCATE MEMORY", "BAD_ALLOC")):
        infrastructure = "MEMORY_ERROR"
    elif any(
        marker in upper for marker in ("ERROR WHILE LOADING SHARED LIBRARIES", "UNABLE TO LAUNCH", "CANNOT EXECUTE")
    ):
        infrastructure = "LAUNCH_OR_RUNTIME_ERROR"
    if infrastructure and infrastructure not in job["infrastructure_failures"]:
        job["infrastructure_failures"].append(infrastructure)
    if "ORCA FINISHED BY ERROR TERMINATION" in upper or re.match(r"^ERROR(?:\s|:|$)", upper):
        job["fatal_marker"] = "ENGINE_ERROR"
        if "ENGINE_ERROR" not in job["fatal_markers"]:
            job["fatal_markers"].append("ENGINE_ERROR")
    if "SCF NOT CONVERGED" in upper or "SCF DID NOT CONVERGE" in upper:
        job["_scf_failed"] = True
        job["scf_failure_observed"] = True
        job["fatal_marker"] = "SCF_NOT_CONVERGED"
        if "SCF_NOT_CONVERGED" not in job["fatal_markers"]:
            job["fatal_markers"].append("SCF_NOT_CONVERGED")
    if "THE OPTIMIZATION DID NOT CONVERGE" in upper or "MAXIMUM NUMBER OF OPTIMIZATION CYCLES" in upper:
        job["_geometry_failed"] = True
        job["geometry_failure_observed"] = True
    if match := MPI_COUNT_RE.match(text):
        count = int(match.group(1))
        if count < 1 or count > 2**31 - 1:
            _fail(job, "INVALID_MPI_PROCESS_COUNT")
        elif job["observed_mpi_processes"] is not None and job["observed_mpi_processes"] != count:
            _fail(job, "INCONSISTENT_MPI_PROCESS_COUNT")
        else:
            job["observed_mpi_processes"] = count
    if re.fullmatch(r"\**\s*ORCA TERMINATED NORMALLY\s*\**", upper):
        job["normal_termination"] = True
    if re.fullmatch(r"\**\s*THE OPTIMIZATION HAS CONVERGED\s*\**", upper):
        job["geometry_converged"] = True
    converged = SCF_RE.match(text)
    if SCF_START_RE.match(text) or converged:
        job["_solvation_context"] = False
        job["normal_termination"] = False
        job["electronic_converged"] = bool(converged)
        job["spin_squared"] = None
        job["ideal_spin_squared"] = None
        job["energy_hartree"] = None
        job["energy"]["value"] = None
        job["_seen_output"] = True
        if converged:
            job["scf_iterations"] = (job["scf_iterations"] or 0) + int(converged.group(1))
    if match := ATOM_RE.match(text):
        count = int(match.group(1))
        if count < 1 or count > MAX_ATOMS:
            _fail(job, "INVALID_ATOM_COUNT")
        elif job["atom_count"] is not None and count != job["atom_count"]:
            _fail(job, "INCONSISTENT_ATOM_COUNT")
        else:
            job["atom_count"] = count
    for pattern, field in ((SPIN_RE, "spin_squared"), (IDEAL_SPIN_RE, "ideal_spin_squared")):
        if match := pattern.match(text):
            job[field] = _number(match.group(1))
            if job[field] < 0:
                _fail(job, "NEGATIVE_SPIN_SQUARED")
    if match := ENERGY_RE.match(text):
        job["normal_termination"] = False
        job["energy_hartree"] = None
        job["energy"]["value"] = None
        job["_seen_output"] = True
        token = match.group(1).strip()
        job["energy_hartree"], job["energy"]["value"] = _number(token), _number(token, HARTREE_TO_EV)
    if match := TIME_RE.match(text):
        job["elapsed_time_s"] = sum(
            int(part) * factor for part, factor in zip(match.groups(), (86400, 3600, 60, 1, 0.001), strict=True)
        )
    if upper == "VIBRATIONAL FREQUENCIES":
        job["normal_termination"] = False
        if job["_frequency"] is not None:
            _close_frequencies(job)
        job["_frequency"] = []
        job["frequency_complete"] = False
        job["frequency_cm1"] = None
        return
    if job["_frequency"] is not None:
        block = job["_frequency"]
        if match := FREQUENCY_RE.match(text):
            if int(match.group(1)) != len(block) or len(block) >= 3 * MAX_ATOMS:
                _fail(job, "FREQUENCY_INDEX_OR_SIZE_ERROR")
            else:
                block.append(_number(match.group(2)))
            return
        if block and (stripped and stripped.strip("-")):
            if re.match(r"^\s*\d+:", text):
                _fail(job, "MALFORMED_FREQUENCY_ROW")
            _close_frequencies(job)
    if re.fullmatch(r"CARTESIAN COORDINATES \(ANGSTRO(?:E)?M\)", upper):
        if job["_coordinates"] is not None:
            _close_coordinates(job)
        job["_coordinates"] = []
        job["atomic_symbols"] = None
        job["final_coordinates_angstrom"] = None
        return
    if job["_coordinates"] is not None:
        rows = job["_coordinates"]
        if match := COORDINATE_RE.match(text):
            symbol = match.group(1)
            if symbol not in ELEMENTS or len(rows) >= MAX_ATOMS:
                _fail(job, "COORDINATE_SYMBOL_OR_SIZE_ERROR")
            else:
                rows.append((symbol, [_number(value) for value in match.groups()[1:]]))
        elif rows or (stripped and stripped.strip("-")):
            _close_coordinates(job)


def _task(request: str, keywords: set[str], job: dict[str, Any]) -> str:
    requested = request.lower().replace("+", "")
    if requested not in {"auto", "sp", "opt", "freq", "optfreq", "engrad"}:
        raise ValueError("task must be auto, SP, Opt, Freq, OptFreq or EnGrad")
    if requested != "auto":
        return requested
    opt = (
        bool(keywords & {"opt", "tightopt", "verytightopt", "looseopt", "optfreq"})
        or job["geometry_converged"] is not None
        or job["_geometry_failed"]
    )
    freq = bool(keywords & {"freq", "numfreq", "anfreq", "optfreq"}) or job["frequency_cm1"] is not None
    return (
        "optfreq" if opt and freq else "opt" if opt else "freq" if freq else "engrad" if "engrad" in keywords else "sp"
    )


def parse_engrad(path: Path) -> dict[str, Any]:
    """Read N, energy, complete 3N gradients, and optional N atom/Bohr rows."""
    path = Path(path)
    source = _source()
    rows: list[list[str]] = []
    errors: list[str] = []
    for _, _, line in _lines(path, source):
        payload = line.split("#", 1)[0].strip()
        if payload:
            if len(rows) >= 4 * MAX_ATOMS + 2:
                if not errors:
                    errors.append("ENGRAD_RESOURCE_LIMIT")
                # Keep hashing the full source; do not retain more tokens.
            elif not errors:
                fields = payload.split()
                if len(fields) > 4 or any(len(field) > 128 for field in fields):
                    errors.append("MALFORMED_ENGRAD_ROW")
                else:
                    rows.append(fields)
    result: dict[str, Any] = {
        "parser_accepted": False,
        "atom_count": None,
        "energy_hartree": None,
        "gradients": {"values": None, "unit": "hartree/bohr"},
        "forces": {"values": None, "unit": "eV/angstrom"},
        "atomic_numbers": None,
        "coordinates_bohr": None,
        "scientific_acceptance": "PENDING",
        "source_artifact": {"path": path.name, "sha256": source["source_sha256"]},
        **source,
    }
    errors.extend(source["errors"])
    try:
        if errors or len(rows) < 2 or len(rows[0]) != 1 or len(rows[1]) != 1:
            raise ValueError("missing or malformed atom-count/energy headers")
        count = int(rows[0][0])
        if not 0 < count <= MAX_ATOMS or len(rows) not in {2 + 3 * count, 2 + 4 * count}:
            raise ValueError("engrad must contain exactly 3N gradients and optionally N atom rows")
        energy = _number(rows[1][0])
        gradient_rows = rows[2 : 2 + 3 * count]
        if any(len(row) != 1 for row in gradient_rows):
            raise ValueError("gradient components must be individual rows")
        flattened = [_number(row[0]) for row in gradient_rows]
        forces = [_number(row[0], -HARTREE_TO_EV / BOHR_TO_ANGSTROM) for row in gradient_rows]
        atoms: list[int] | None = None
        coordinates: list[list[float]] | None = None
        if len(rows) == 2 + 4 * count:
            atoms, coordinates = [], []
            for row in rows[2 + 3 * count :]:
                if len(row) != 4:
                    raise ValueError("atom rows must contain Z and three Bohr coordinates")
                z = _number(row[0])
                if not z.is_integer() or not 1 <= z <= 118:
                    raise ValueError("invalid atomic number")
                atoms.append(int(z))
                coordinates.append([_number(value) for value in row[1:]])
        result.update(atom_count=count, energy_hartree=energy, atomic_numbers=atoms, coordinates_bohr=coordinates)
        result["gradients"]["values"] = [flattened[start : start + 3] for start in range(0, len(flattened), 3)]
        result["forces"]["values"] = forces
    except (ValueError, OverflowError) as exc:
        errors.append(f"INVALID_ENGRAD:{exc}")
    result["errors"] = sorted(set(errors))
    result["parser_accepted"] = not errors and source["source_complete"]
    return result


def _attach_engrad(result: dict[str, Any], path: Path, reasons: list[str]) -> None:
    gradient = parse_engrad(path)
    result["engrad"] = gradient
    if not gradient["parser_accepted"]:
        reasons.append("ENGRAD_PARSE_FAILED")
        return
    if result["atom_count"] != gradient["atom_count"] or result["energy_hartree"] is None:
        reasons.append("ENGRAD_ATOM_COUNT_OR_ENERGY_MISSING")
        return
    if abs(result["energy_hartree"] - gradient["energy_hartree"]) > 1e-8:
        reasons.append("ENGRAD_ENERGY_MISMATCH")
        return
    if gradient["coordinates_bohr"] is not None and result["final_coordinates_angstrom"] is not None:
        symbols = [ELEMENTS[z - 1] for z in gradient["atomic_numbers"]]
        coordinates = [[value * BOHR_TO_ANGSTROM for value in row] for row in gradient["coordinates_bohr"]]
        if symbols != result["atomic_symbols"] or any(
            abs(a - b) > 5e-6
            for left, right in zip(coordinates, result["final_coordinates_angstrom"], strict=True)
            for a, b in zip(left, right, strict=True)
        ):
            reasons.append("ENGRAD_GEOMETRY_OR_ATOM_ORDER_MISMATCH")
            return
    else:
        result["warnings"].append("engrad atom-order/geometry binding unavailable; only atom count and energy matched")
    result["gradients"] = gradient["gradients"]
    result["forces"] = gradient["forces"]


def parse(path: Path, *, task: str = "auto", engrad_path: Path | None = None) -> dict[str, Any]:
    """Parse the final ORCA invocation, with task-specific completeness checks."""
    path = Path(path)
    _task(task, set(), _fresh(path, 1, 0))  # Reject an invalid requested contract before reading.
    source = _source()
    job = _fresh(path, 1, 0)
    count = 1
    for line_number, offset, text in _lines(path, source):
        if ECHO_RE.match(text) is None and not job["_echo"]:
            banner = BANNER_RE.match(text)
            version = VERSION_RE.match(text)
            if banner or version:
                new = bool(banner and job["_seen_banner"]) or bool(version and job["_seen_version"])
                new |= bool(banner and (job["_seen_version"] or job["_seen_output"]))
                if new:
                    count += 1
                    if count > MAX_JOBS:
                        _fail(job, "JOB_COUNT_RESOURCE_LIMIT")
                        # Continue source hashing but stop updating observations.
                        continue
                    job = _fresh(path, line_number, offset)
                if banner:
                    job["_seen_banner"] = True
                if version:
                    job["_seen_version"] = True
                    job["engine_version"] = version.group(1)
                continue
            if text.strip() == "INPUT FILE" and job["_seen_output"]:
                count += 1
                job = _fresh(path, line_number, offset)
        if count > MAX_JOBS:
            continue
        try:
            _observe(job, text)
        except (ValueError, OverflowError) as exc:
            _fail(job, f"NUMERIC_OR_BLOCK_ERROR:line={line_number}:{exc}")
    _close_coordinates(job)
    _close_frequencies(job)
    selected = _task(task, job["_keywords"], job)
    reasons = [*source["errors"], *job["_errors"]]
    if job["_echo_block"] is not None:
        reasons.append("INPUT_BLOCK_UNCLOSED")
    if job["_keywords"] & {"optts", "irc", "neb", "neb-ts", "goat", "md", "scan"}:
        reasons.append("TASK_OUTSIDE_ADAPTER_SCOPE")
    observed = _task("auto", job["_keywords"], job)
    if (
        task.lower() != "auto"
        and observed != selected
        and (job["_keywords"] or job["geometry_converged"] is not None or job["frequency_cm1"] is not None)
    ):
        reasons.append("EXPECTED_TASK_MISMATCH")
    if job["engine_version"] is None:
        reasons.append("ENGINE_VERSION_MISSING")
    elif job["engine_version"].split(".", 1)[0] not in {"5", "6"}:
        reasons.append("ENGINE_VERSION_OUTSIDE_ADAPTER_SCOPE")
    if job["fatal_marker"]:
        reasons.append(job["fatal_marker"])
    reasons.extend(job["infrastructure_failures"])
    if job["_scf_failed"]:
        reasons.append("SCF_NOT_CONVERGED")
        job["electronic_converged"] = False
    if job["_geometry_failed"]:
        job["geometry_converged"] = False
        reasons.append("GEOMETRY_NOT_CONVERGED")
    if not job["normal_termination"]:
        reasons.append("NORMAL_TERMINATION_MISSING")
    if not job["electronic_converged"]:
        reasons.append("SCF_CONVERGENCE_MISSING")
    if job["energy_hartree"] is None:
        reasons.append("FINAL_JOB_ENERGY_MISSING")
    if selected in {"opt", "optfreq"} and job["geometry_converged"] is not True:
        reasons.append("GEOMETRY_CONVERGENCE_MISSING")
    if selected in {"freq", "optfreq"} and not job["frequency_complete"]:
        reasons.append("COMPLETE_FREQUENCIES_MISSING")
    if engrad_path is not None:
        _attach_engrad(job, Path(engrad_path), reasons)
    elif selected == "engrad":
        reasons.append("ENGRAD_ARTIFACT_REQUIRED")
    result = {key: value for key, value in job.items() if not key.startswith("_")}
    result.update({key: value for key, value in source.items() if key != "errors"})
    result["source_artifact"]["sha256"] = source["source_sha256"]
    result.update(task_requested=task, task=selected, job_index=count, job_count=count)
    result["negative_frequencies_cm1"] = [value for value in job["frequency_cm1"] or [] if value < 0]
    result["imaginary_frequencies_cm1"] = [value for value in job["frequency_cm1"] or [] if value < -20]
    result["parser_accepted"] = not reasons and source["source_complete"]
    result["parser_acceptance_reasons"] = sorted(set(reasons)) or [
        "termination, SCF and requested task completeness passed"
    ]
    if not result["parser_accepted"]:
        result["failed_stage"] = (
            "source" if not source["source_complete"] else "engine" if job["fatal_marker"] else "task"
        )
    if count > 1:
        result["warnings"].append("concatenated invocations: only the final invocation determines acceptance")
    result["warnings"] = sorted(set(result["warnings"]))
    return result
