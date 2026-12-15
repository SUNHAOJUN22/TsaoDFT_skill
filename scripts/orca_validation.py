#!/usr/bin/env python3
"""Prepare, execute with existing signed HPC approval, and assess 30 ORCA cases.

The protocol is fixed in code. Input coordinates are mathematically constructed
software-validation inputs, not measurements or user research data. Preparation
never executes an engine; execution never grants approval or registers L3.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import json
import math
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HPC = ROOT / "skills/tsao-dft-hpc-provenance/scripts"
MOLECULAR = ROOT / "skills/tsao-dft-researcher/scripts"
for directory in (HPC, MOLECULAR):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import generate_job_script as job_scripts  # noqa: E402 -- standalone Skill runtime paths are initialized above
import orca_output  # noqa: E402 -- standalone Skill runtime paths are initialized above
import preflight_orca_input as orca_preflight  # noqa: E402 -- standalone Skill runtime paths are initialized above
import shell_contract as shell  # noqa: E402 -- standalone Skill runtime paths are initialized above
from validate_hpc_manifest import validate as validate_manifest  # noqa: E402 -- standalone Skill runtime paths

PROTOCOL_ID = "tsao-orca-real-validation-30-v1"
BOHR_ANGSTROM = 0.529177210903
MAX_JSON_BYTES = 16 * 1024 * 1024
THREADS = {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
SOURCE_FILES = (
    "scripts/orca_validation.py",
    "skills/tsao-dft-researcher/scripts/preflight_orca_input.py",
    "skills/tsao-dft-hpc-provenance/scripts/orca_output.py",
    "skills/tsao-dft-hpc-provenance/scripts/validate_hpc_manifest.py",
    "skills/tsao-dft-hpc-provenance/scripts/generate_job_script.py",
    "skills/tsao-dft-hpc-provenance/scripts/shell_contract.py",
)


class ValidationError(ValueError):
    """A plan or an evidence record is outside the fixed protocol."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _write_new(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(_json_bytes(value))


def _read_json(path: Path) -> dict[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValidationError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def constant(value: str) -> Any:
        raise ValidationError(f"nonfinite JSON value: {value}")

    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValidationError("JSON document exceeds the protocol resource limit")
    document = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    if not isinstance(document, dict):
        raise ValidationError("JSON document must be an object")
    return document


def _contained(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or any(c in relative for c in "\\:\x00\r\n"):
        raise ValidationError("artifact path must be a portable relative path")
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValidationError("artifact path escapes its evidence root")
    resolved = (root / path).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValidationError("artifact symlink escapes its evidence root") from exc
    return resolved


def _sources() -> dict[str, str]:
    return {name: shell.sha256_file(ROOT / name) for name in SOURCE_FILES}


def protocol() -> dict[str, Any]:
    """The only accepted case set, ordering, numerical policy and cost ceilings."""
    water: list[list[Any]] = [["O", 0.0, 0.0, 0.0], ["H", 0.757, 0.0, 0.586], ["H", -0.757, 0.0, 0.586]]
    distorted: list[list[Any]] = [["O", 0.0, 0.0, 0.0], ["H", 0.82, 0.02, 0.61], ["H", -0.72, -0.03, 0.67]]
    hf = "HF def2-SVP VeryTightSCF NoAutoStart NoSym"
    dft = "B3LYP def2-SVP RIJCOSX def2/J DEFGRID3 TightSCF NoAutoStart NoSym"
    cases: list[dict[str, Any]] = []

    def add(
        case_id: str,
        keywords: str,
        atoms: list[list[Any]],
        *,
        task: str = "SP",
        nprocs: int = 1,
        timeout: int = 60,
        multiplicity: int = 1,
        blocks: list[str] | None = None,
        group: str = "functional",
        expected_failure: str | None = None,
    ) -> None:
        cases.append(
            {
                "id": case_id,
                "keywords": keywords,
                "task": task,
                "atoms_angstrom": copy.deepcopy(atoms),
                "charge": 0,
                "multiplicity": multiplicity,
                "nprocs": nprocs,
                "maxcore_mb_per_process": 512,
                "memory_gb": 2 * nprocs,
                "timeout_s": timeout,
                "blocks": blocks or [],
                "group": group,
                "expected_failure": expected_failure,
            }
        )

    for repeat in range(1, 4):
        add(f"water-sp-serial-r{repeat}", hf + " SP", water, group="serial")
        add(f"water-sp-pal2-r{repeat}", hf + " SP", water, nprocs=2, group="parallel")
    add("water-gradient", hf + " EnGrad", distorted, task="EnGrad", group="gradient")
    for atom in range(3):
        for axis, axis_name in enumerate("xyz"):
            for sign, label in ((-1, "minus"), (1, "plus")):
                displaced = copy.deepcopy(distorted)
                displaced[atom][axis + 1] += sign * 1e-3 * BOHR_ANGSTROM
                add(f"water-fd-a{atom}-{axis_name}-{label}", hf + " SP", displaced, group="finite_difference")
    add("water-optfreq", dft + " TightOpt Freq", water, task="OptFreq", timeout=600, group="frequency")
    add(
        "oh-open-shell",
        "UHF def2-SVP VeryTightSCF NoAutoStart NoSym EnGrad",
        [["O", 0.0, 0.0, 0.0], ["H", 0.0, 0.0, 0.97]],
        task="EnGrad",
        timeout=120,
        multiplicity=2,
        group="open_shell",
    )
    add("water-cpcm", hf + " SP CPCM(Water)", water, timeout=120, group="solvation")
    add("negative-scf", hf + " SP", distorted, blocks=["%scf MaxIter 1 end"], expected_failure="SCF_NOT_CONVERGED")
    add(
        "negative-opt",
        dft + " TightOpt",
        distorted,
        task="Opt",
        blocks=["%geom MaxIter 1 end"],
        expected_failure="GEOMETRY_NOT_CONVERGED",
    )
    return {
        "id": PROTOCOL_ID,
        "case_count": 30,
        "coordinate_source": "mathematically constructed software-validation inputs; not measured or user research data",
        "platforms": ["Linux", "Windows"],
        "execution": "single-node CPU; ORCA driver manages PAL",
        "thresholds": {
            "finite_difference_step_bohr": 1e-3,
            "gradient_max_abs_error_hartree_per_bohr": 5e-5,
            "parallel_energy_span_hartree": 1e-7,
            "coordinate_binding_angstrom": 5e-6,
            "imaginary_frequency_cutoff_cm1": -20.0,
            "positive_vibration_cutoff_cm1": 20.0,
            "water_frequency_count": 9,
            "water_positive_vibration_count": 3,
            "oh_spin_squared_target": 0.75,
            "oh_spin_squared_max_abs_deviation": 0.1,
        },
        "cases": cases,
        "budget": {
            "maximum_reserved_wall_s": sum(case["timeout_s"] for case in cases),
            "maximum_reserved_core_s": sum(case["timeout_s"] * case["nprocs"] for case in cases),
            "meaning": "cumulative execution ceilings, not predictions or measurements",
        },
    }


def input_text(case: dict[str, Any]) -> str:
    lines = [
        "# MATHEMATICALLY CONSTRUCTED SOFTWARE-VALIDATION INPUT; NOT MEASURED DATA",
        "! " + case["keywords"],
        f"%pal nprocs {case['nprocs']} end",
        f"%maxcore {case['maxcore_mb_per_process']}",
        *case["blocks"],
        f"* xyz {case['charge']} {case['multiplicity']}",
    ]
    for atom in case["atoms_angstrom"]:
        lines.append(str(atom[0]) + " " + " ".join(f"{float(value):.15f}" for value in atom[1:]))
    return "\n".join([*lines, "*", ""])


def method_identity(case: dict[str, Any]) -> dict[str, Any]:
    return {key: case[key] for key in ("keywords", "task", "atoms_angstrom", "charge", "multiplicity", "blocks")}


def _case_records(specification: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": case["id"],
            "input": f"cases/{case['id']}/job.inp",
            "manifest": f"cases/{case['id']}/manifest.json",
            "input_sha256": shell.sha256_bytes(input_text(case).encode()),
            "method_identity": method_identity(case),
            "method_fingerprint_id": shell.sha256_object(method_identity(case)),
        }
        for case in specification["cases"]
    ]


def _engine_identity(executable: str | None, version: str | None, mpi: str | None) -> dict[str, Any]:
    selected = executable if executable is not None else shutil.which("orca")
    path = Path(selected).expanduser().resolve() if selected else None
    errors: list[str] = []
    digest = None
    if path is None or not path.is_file():
        errors.append("ORCA_EXECUTABLE_NOT_AVAILABLE")
    elif path.name.lower() not in {"orca", "orca.exe"}:
        errors.append("ORCA_EXECUTABLE_NAME_OUTSIDE_SCOPE")
    elif os.name != "nt" and not os.access(path, os.X_OK):
        errors.append("ORCA_EXECUTABLE_NOT_EXECUTABLE")
    else:
        digest = shell.sha256_file(path)
    for value, name in ((version, "ENGINE_VERSION"), (mpi, "MPI_IDENTITY")):
        if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
            errors.append(f"{name}_NOT_DECLARED")
    if platform.system() not in {"Linux", "Windows"}:
        errors.append("PLATFORM_OUTSIDE_SCOPE")
    return {
        "executable": str(path) if path is not None else None,
        "executable_sha256": digest,
        "expected_version": version,
        "mpi_identity": mpi,
        "identity_source": "declared; version checked against real output",
        "environment_errors": errors,
        "execution_performed": False,
    }


def _manifest(campaign: dict[str, Any], case: dict[str, Any], campaign_sha: str) -> dict[str, Any]:
    identity = method_identity(case)
    seconds = case["timeout_s"]
    walltime = f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return {
        "schema_version": "1.2",
        "job_id": case["id"],
        "candidate_id": case["id"],
        "engine": "orca",
        "engine_version": campaign["engine"]["expected_version"] or "NOT_AVAILABLE",
        "support_level": "L2_VALIDATED_ADAPTER",
        "method_fingerprint_id": shell.sha256_object(identity),
        "executable": campaign["engine"]["executable"] or "NOT_AVAILABLE",
        "input": "job.inp",
        "stdout": "job.out",
        "stderr": "job.stderr",
        "workdir": ".",
        "scheduler": "local",
        "launcher": "",
        "resources": {
            "nodes": 1,
            "tasks_per_node": case["nprocs"],
            "cpus_per_task": 1,
            "memory_gb": case["memory_gb"],
            "walltime": walltime,
            "gpus_per_node": 0,
        },
        "orca": {"nprocs": case["nprocs"], "maxcore_mb_per_process": case["maxcore_mb_per_process"]},
        "environment": {"modules": [], "source": [], "variables": dict(THREADS)},
        "expected_outputs": [
            "job.out",
            "job.stderr",
            *(["job.engrad"] if case["task"] == "EnGrad" else []),
            *(["job.hess", "job.xyz"] if case["task"] == "OptFreq" else []),
        ],
        "checkpoint_policy": "preserve",
        "scratch": {"path": "scratch", "preserve_on_failure": True},
        "preflight": {
            "argv": [sys.executable, str(MOLECULAR / "preflight_orca_input.py"), "job.inp", "--json"],
            "run_in_job": False,
        },
        "parser": {
            "argv": [
                sys.executable,
                str(MOLECULAR / "parse_orca.py"),
                "job.out",
                "--task",
                case["task"].lower(),
                "--json",
            ],
            "run_in_job": False,
        },
        "approval": "pending",
        "orca_validation": {
            "protocol_id": PROTOCOL_ID,
            "protocol_sha256": campaign["protocol_sha256"],
            "campaign_sha256": campaign_sha,
            "input_sha256": shell.sha256_bytes(input_text(case).encode()),
            "method_identity": identity,
            "timeout_s": seconds,
            "executable_sha256": campaign["engine"]["executable_sha256"],
            "adapter_sources": campaign["adapter_sources"],
        },
    }


def prepare(
    out: Path,
    *,
    orca_executable: str | None = None,
    engine_version: str | None = None,
    mpi_identity: str | None = None,
) -> dict[str, Any]:
    """Create a fresh protocol package. This function contains no engine launch."""
    out = Path(out).resolve()
    if out.exists():
        raise ValidationError("prepare requires a new directory; existing evidence is never overwritten")
    specification = protocol()
    engine = _engine_identity(orca_executable, engine_version, mpi_identity)
    campaign = {
        "schema_version": "orca-validation-campaign-1.0",
        "prepared_at": _now(),
        "protocol": specification,
        "protocol_sha256": shell.sha256_object(specification),
        "engine": engine,
        "adapter_sources": _sources(),
        "cases": _case_records(specification),
        "preparation_state": "BLOCKED_ENV" if engine["environment_errors"] else "PREPARED",
        "execution_state": "NOT_RUN",
        "scientific_acceptance": "PENDING",
        "public_support_level": "L2_VALIDATED_ADAPTER",
        "performance_qualification": "UNQUALIFIED",
    }
    out.mkdir(parents=True)
    campaign_path = out / "campaign.json"
    _write_new(campaign_path, campaign)
    campaign_sha = shell.sha256_file(campaign_path)
    errors: list[str] = []
    for case in specification["cases"]:
        case_dir = out / "cases" / case["id"]
        case_dir.mkdir(parents=True)
        (case_dir / "job.inp").write_bytes(input_text(case).encode())
        result = orca_preflight.preflight(case_dir / "job.inp", available_memory_mb=1000 * case["memory_gb"])
        _write_new(case_dir / "preflight.json", result)
        errors.extend(f"{case['id']}: {error}" for error in result["errors"])
        manifest = _manifest(campaign, case, campaign_sha)
        _write_new(case_dir / "manifest.json", manifest)
        manifest_errors, manifest_warnings = validate_manifest(manifest, approval_root=out)
        _write_new(case_dir / "manifest-preflight.json", {"errors": manifest_errors, "warnings": manifest_warnings})
        # Pending scripts are useful handoff artifacts, and their existing guard
        # exits before execution. The run subcommand validates signed JSON again.
        for name, builder in (("job.sh", job_scripts.build_posix), ("job.ps1", job_scripts.build_powershell)):
            (case_dir / name).write_text(builder(manifest), encoding="utf-8", newline="\n")
    report = {
        "ok": not errors,
        "state": campaign["preparation_state"],
        "execution_state": "NOT_RUN",
        "engine_invocations": 0,
        "case_count": len(specification["cases"]),
        "campaign": str(campaign_path),
        "campaign_sha256": campaign_sha,
        "environment_errors": engine["environment_errors"],
        "errors": errors,
        "maximum_reserved_wall_s": specification["budget"]["maximum_reserved_wall_s"],
        "maximum_reserved_core_hours": specification["budget"]["maximum_reserved_core_s"] / 3600,
    }
    _write_new(out / "preparation.json", report)
    return report


def validate_campaign(path: Path, *, require_engine: bool = False) -> tuple[dict[str, Any], str]:
    path = Path(path).resolve()
    campaign = _read_json(path)
    expected = protocol()
    if campaign.get("schema_version") != "orca-validation-campaign-1.0":
        raise ValidationError("unknown campaign schema")
    if campaign.get("protocol") != expected or campaign.get("protocol_sha256") != shell.sha256_object(expected):
        raise ValidationError("protocol cases, thresholds, ordering or budgets changed")
    if campaign.get("cases") != _case_records(expected):
        raise ValidationError("case list, input identity or method identity changed")
    if campaign.get("adapter_sources") != _sources():
        raise ValidationError("adapter source identity changed; prepare and review a new campaign")
    for case in campaign["cases"]:
        input_path = _contained(path.parent, case["input"])
        if not input_path.is_file() or shell.sha256_file(input_path) != case["input_sha256"]:
            raise ValidationError(f"input SHA-256 mismatch: {case['id']}")
    engine = campaign.get("engine")
    if not isinstance(engine, dict):
        raise ValidationError("engine identity missing")
    if require_engine:
        if engine.get("environment_errors"):
            raise ValidationError("BLOCKED_ENV: " + ", ".join(engine["environment_errors"]))
        executable = engine.get("executable")
        if not isinstance(executable, str) or not Path(executable).is_absolute() or not Path(executable).is_file():
            raise ValidationError("ORCA executable is unavailable")
        if shell.sha256_file(Path(executable)) != engine.get("executable_sha256"):
            raise ValidationError("ORCA executable SHA-256 changed")
        if not engine.get("expected_version") or not engine.get("mpi_identity"):
            raise ValidationError("exact engine version and MPI identity must be declared")
        if platform.system() not in expected["platforms"]:
            raise ValidationError("execution platform is outside this protocol")
    return campaign, shell.sha256_file(path)


def _reviewed_manifest(
    path: Path,
    campaign: dict[str, Any],
    case: dict[str, Any],
    campaign_sha: str,
    approval_root: Path,
    *,
    execution_time: datetime | None = None,
) -> dict[str, Any]:
    manifest = _read_json(path)
    base = _manifest(campaign, case, campaign_sha)
    mutable = {"approval", "approval_attestation", "approval_public_key"}
    if {key: value for key, value in manifest.items() if key not in mutable} != {
        key: value for key, value in base.items() if key not in mutable
    }:
        raise ValidationError(f"{case['id']}: reviewed execution differs from the fixed campaign")
    if manifest.get("approval") != "approved":
        raise ValidationError(f"{case['id']}: signed approval=approved is required; pending/not_required cannot run")
    errors, _ = validate_manifest(manifest, approval_root=approval_root)
    # A historical receipt is checked at its recorded execution instant. The
    # run path never supplies this argument and still requires current approval.
    if execution_time is not None and isinstance(manifest.get("approval_attestation"), dict):
        key_name = manifest.get("approval_public_key")
        if not isinstance(key_name, str):
            raise ValidationError("historical approval public key is missing")
        key = _contained(approval_root, key_name)
        historical = shell.verify_signed_attestation(
            manifest["approval_attestation"],
            key.read_bytes(),
            {
                "manifest_sha256": shell.manifest_sha256(manifest),
                "benchmark_plan_id": (manifest.get("acceleration") or {}).get("benchmark_plan_id"),
                "candidate_id": manifest.get("candidate_id") or manifest.get("job_id"),
                "method_fingerprint_digest": shell.sha256_object(
                    {"method_fingerprint_id": manifest.get("method_fingerprint_id")}
                ),
            },
            now=execution_time,
        )
        temporal = {
            "attestation has expired",
            "attestation issued_at is in the future",
            "approved manifest has validation errors",
        }
        errors = [error for error in errors if error not in temporal] + historical
    if errors:
        raise ValidationError(f"{case['id']}: " + "; ".join(errors))
    return manifest


def _runtime_identity(engine: dict[str, Any]) -> dict[str, Any]:
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "host": platform.node(),
        "processor": platform.processor() or "NOT_AVAILABLE",
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "engine_sha256": engine["executable_sha256"],
        "engine_version_expected": engine["expected_version"],
        "mpi_identity_declared": engine["mpi_identity"],
        "thread_environment": dict(THREADS),
    }


def _reserved(root: Path, campaign_sha: str, cases: dict[str, dict[str, Any]]) -> tuple[int, int]:
    wall = cores = 0
    attempts = root / "attempts"
    if not attempts.exists():
        return wall, cores
    for path in sorted(attempts.iterdir()):
        if not path.is_dir() or path.is_symlink():
            raise ValidationError("unexpected entry in attempts; previous evidence needs review")
        reservation = _read_json(path / "reservation.json")
        if reservation.get("campaign_sha256") != campaign_sha or reservation.get("case_id") not in cases:
            raise ValidationError("prior attempt belongs to another campaign or an unknown case")
        case = cases[reservation["case_id"]]
        wall += case["timeout_s"]
        cores += case["timeout_s"] * case["nprocs"]
    return wall, cores


def _kill_tree(process: subprocess.Popen[Any]) -> bool:
    if sys.platform == "win32":
        taskkill = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32/taskkill.exe"
        killed = subprocess.run(
            [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
            shell=False,
            capture_output=True,
            timeout=15,
            check=False,
        )
        if killed.returncode != 0:
            process.kill()
            return False
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    return True


def _artifact_hashes(attempt: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(attempt.rglob("*")):
        if path.is_symlink():
            raise ValidationError("output symlinks cannot become evidence artifacts")
        if path.is_file() and path != attempt / "receipt.json":
            result[path.relative_to(attempt).as_posix()] = shell.sha256_file(path)
    return result


def _execute(
    root: Path,
    campaign: dict[str, Any],
    case: dict[str, Any],
    campaign_sha: str,
    manifest: dict[str, Any],
    launch_counter: list[int],
) -> dict[str, Any]:
    attempt_id = f"{case['id']}-{uuid.uuid4().hex}"
    attempt = root / "attempts" / attempt_id
    attempt.mkdir(parents=True)
    _write_new(
        attempt / "reservation.json",
        {
            "campaign_sha256": campaign_sha,
            "case_id": case["id"],
            "reserved_at": _now(),
            "timeout_s": case["timeout_s"],
            "nprocs": case["nprocs"],
        },
    )
    input_path = root / "cases" / case["id"] / "job.inp"
    shutil.copyfile(input_path, attempt / "job.inp")
    authorization = attempt / "authorization"
    authorization.mkdir()
    _write_new(authorization / "manifest.json", manifest)
    key_path = _contained(root, manifest["approval_public_key"])
    key_copy = _contained(authorization, manifest["approval_public_key"])
    if key_copy == authorization / "manifest.json":
        raise ValidationError("approval key path collides with the manifest evidence path")
    key_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(key_path, key_copy)
    # Revalidate the copied signed object and bytes immediately before launch.
    _reviewed_manifest(authorization / "manifest.json", campaign, case, campaign_sha, authorization)
    executable = Path(campaign["engine"]["executable"])
    executable_before = shell.sha256_file(executable)
    expected_input = shell.sha256_bytes(input_text(case).encode())
    if (
        executable_before != campaign["engine"]["executable_sha256"]
        or shell.sha256_file(attempt / "job.inp") != expected_input
    ):
        raise ValidationError("execution bytes changed after approval validation")
    argv = job_scripts.execution_argv(manifest)
    environment = os.environ.copy()
    environment.update(THREADS)
    runtime_identity = _runtime_identity(campaign["engine"])
    started_at = _now()
    started = time.monotonic()
    timed_out = False
    tree_killed: bool | None = None
    returncode: int | None = None
    process_error: str | None = None
    invoked = False
    process: subprocess.Popen[Any] | None = None
    options: dict[str, Any] = (
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with (attempt / "job.out").open("xb") as stdout, (attempt / "job.stderr").open("xb") as stderr:
        try:
            process = subprocess.Popen(
                argv,
                cwd=attempt,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                shell=False,
                **options,
            )
            invoked = True
            launch_counter[0] += 1
            try:
                returncode = process.wait(timeout=case["timeout_s"])
            except subprocess.TimeoutExpired:
                timed_out = True
                tree_killed = _kill_tree(process)
                returncode = process.wait(timeout=15)
        except (OSError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
            process_error = f"{type(exc).__name__}: {exc}"
            if process is not None and returncode is None:
                try:
                    tree_killed = _kill_tree(process)
                    returncode = process.wait(timeout=15)
                except (OSError, subprocess.SubprocessError):
                    tree_killed = False
                    with contextlib.suppress(OSError):
                        process.kill()
    wall_s = time.monotonic() - started
    evidence_errors: list[str] = []
    try:
        executable_after = shell.sha256_file(executable) if executable.is_file() else None
        input_after = shell.sha256_file(attempt / "job.inp")
    except OSError as exc:
        executable_after = input_after = None
        evidence_errors.append(f"post-execution identity read failed: {exc}")
    receipt: dict[str, Any] = {
        "schema_version": "orca-validation-attempt-1.0",
        "evidence_kind": "engine_process_receipt",
        "attempt_id": attempt_id,
        "case_id": case["id"],
        "campaign_sha256": campaign_sha,
        "protocol_sha256": campaign["protocol_sha256"],
        "manifest_sha256": shell.manifest_sha256(manifest),
        "argv": argv,
        "started_at": started_at,
        "finished_at": _now(),
        "engine_invoked": invoked,
        "returncode": returncode,
        "timed_out": timed_out,
        "process_error": process_error,
        "process_tree_terminated": tree_killed,
        "wall_s": wall_s,
        "cpu_time_s": None,
        "allocated_core_hours": case["nprocs"] * wall_s / 3600,
        "nprocs_requested": case["nprocs"],
        "mpi_identity_source": "declared; actual process count is read from raw output during assessment",
        "input_sha256_before": expected_input,
        "input_sha256_after": input_after,
        "executable_sha256_before": executable_before,
        "executable_sha256_after": executable_after,
        "runtime_identity": runtime_identity,
        "scientific_acceptance": "PENDING",
        "public_support_level": "L2_VALIDATED_ADAPTER",
    }
    try:
        receipt["artifacts"] = _artifact_hashes(attempt)
    except (OSError, ValidationError) as exc:
        receipt["artifacts"] = {}
        evidence_errors.append(f"artifact capture failed: {exc}")
    receipt["evidence_errors"] = evidence_errors
    _write_new(attempt / "receipt.json", receipt)
    return {"attempt": str(attempt), "receipt_sha256": shell.sha256_file(attempt / "receipt.json"), **receipt}


def _save_report(root: Path, label: str, report: dict[str, Any]) -> dict[str, Any]:
    path = root / "reports" / f"{label}-{uuid.uuid4().hex}.json"
    report["report_path"] = str(path)
    _write_new(path, report)
    return report


def run(campaign_path: Path, *, case_id: str | None = None) -> dict[str, Any]:
    """Run only unchanged, externally signed approved manifests, within ceilings."""
    campaign_path = Path(campaign_path).resolve()
    root = campaign_path.parent
    reports: list[dict[str, Any]] = []
    errors: list[str] = []
    launch_counter = [0]
    lock = root / "RUNNING.lock"
    owns_lock = False
    campaign_sha: str | None = None
    try:
        with lock.open("xb") as stream:
            owns_lock = True
            stream.write(_json_bytes({"process_id": os.getpid(), "started_at": _now()}))
        campaign, campaign_sha = validate_campaign(campaign_path, require_engine=True)
        cases = {case["id"]: case for case in campaign["protocol"]["cases"]}
        if case_id is not None and case_id not in cases:
            raise ValidationError("requested case is not in the fixed campaign")
        selected = [cases[case_id]] if case_id is not None else list(cases.values())
        reviewed = [
            _reviewed_manifest(root / "cases" / case["id"] / "manifest.json", campaign, case, campaign_sha, root)
            for case in selected
        ]
        for case in selected:
            result = orca_preflight.preflight(
                root / "cases" / case["id"] / "job.inp", available_memory_mb=case["memory_gb"] * 1000
            )
            if (
                not result["ok"]
                or result["parsed"]["nprocs"] != case["nprocs"]
                or result["parsed"]["maxcore_mb_per_process"] != 512
            ):
                raise ValidationError(f"{case['id']}: input/resource preflight failed")
        wall, cores = _reserved(root, campaign_sha, cases)
        limits = campaign["protocol"]["budget"]
        if (
            wall + sum(case["timeout_s"] for case in selected) > limits["maximum_reserved_wall_s"]
            or cores + sum(case["timeout_s"] * case["nprocs"] for case in selected) > limits["maximum_reserved_core_s"]
        ):
            raise ValidationError("cumulative timeout/core-hour reservation exceeds the reviewed campaign budget")
        for case, manifest in zip(selected, reviewed, strict=True):
            # Detect edits between sequential runs, not just at the start of a batch.
            validate_campaign(campaign_path, require_engine=True)
            record = _execute(root, campaign, case, campaign_sha, manifest, launch_counter)
            reports.append(record)
            if record["process_error"] or record["process_tree_terminated"] is False or record["evidence_errors"]:
                errors.append("execution stopped after process/cleanup failure; see the preserved attempt receipt")
                break
    except (ValidationError, OSError, ValueError, TypeError, KeyError) as exc:
        errors.append(str(exc))
    finally:
        if owns_lock:
            lock.unlink(missing_ok=True)
    return _save_report(
        root,
        "run",
        {
            "schema_version": "orca-validation-run-1.0",
            "campaign_sha256": campaign_sha,
            "state": "BLOCKED" if errors else "COMPLETED",
            "errors": errors,
            "attempts": reports,
            "engine_invocations": launch_counter[0],
            "scientific_acceptance": "PENDING",
            "public_support_level": "L2_VALIDATED_ADAPTER",
            "performance_qualification": "UNQUALIFIED",
        },
    )


def _finite(value: Any) -> bool:
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def _frequency_files(attempt: Path, artifacts: dict[str, str], parsed: dict[str, Any]) -> dict[str, Any]:
    """Bind raw Hessian bytes and complete final XYZ without certifying a Hessian parser."""
    evidence: dict[str, Any] = {}
    xyz_text = ""
    for name in ("job.hess", "job.xyz"):
        if name not in artifacts:
            raise ValidationError(f"OptFreq raw {name} artifact is missing")
        with (attempt / name).open("rb") as stream:
            raw = stream.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES or not raw.strip() or shell.sha256_bytes(raw) != artifacts[name]:
            raise ValidationError(f"OptFreq {name} is empty, changed, or outside the small-case size limit")
        evidence[name] = {"sha256": artifacts[name], "bytes": len(raw), "numerical_hessian_validation": False}
        if name == "job.xyz":
            xyz_text = raw.decode("utf-8")
    lines = xyz_text.splitlines()
    if len(lines) < 2 or lines[0].strip() != "3":
        raise ValidationError("final water XYZ must declare exactly three atoms")
    rows = [line.split() for line in lines[2:] if line.strip()]
    if len(rows) != 3 or any(len(row) != 4 for row in rows):
        raise ValidationError("final water XYZ must have exactly three complete Cartesian rows")
    if [row[0].capitalize() for row in rows] != parsed["atomic_symbols"]:
        raise ValidationError("final XYZ atom order differs from the actual output")
    xyz = [[float(value) for value in row[1:]] for row in rows]
    if any(not _finite(value) for row in xyz for value in row) or any(
        abs(a - b) > 5e-6
        for left, right in zip(xyz, parsed["final_coordinates_angstrom"] or [], strict=True)
        for a, b in zip(left, right, strict=True)
    ):
        raise ValidationError("final XYZ coordinates are nonfinite or differ from the actual output")
    evidence["job.xyz"]["coordinates_match_output"] = True
    return evidence


def _receipt_anchors(root: Path, campaign_sha: str) -> dict[str, list[dict[str, str]]]:
    """Use original run reports as consistency anchors, not authenticity signatures."""
    anchors: dict[str, list[dict[str, str]]] = {}
    for path in sorted((root / "reports").glob("run-*.json")):
        report = _read_json(path)
        if report.get("schema_version") != "orca-validation-run-1.0" or report.get("campaign_sha256") != campaign_sha:
            continue
        attempts = report.get("attempts")
        if not isinstance(attempts, list):
            raise ValidationError("run report has a malformed attempt list")
        for record in attempts:
            if not isinstance(record, dict) or record.get("campaign_sha256") != campaign_sha:
                raise ValidationError("run report attempt identity is malformed")
            attempt_id = record.get("attempt_id")
            digest = record.get("receipt_sha256")
            if not isinstance(attempt_id, str) or not isinstance(digest, str):
                raise ValidationError("run report receipt anchor is missing")
            anchors.setdefault(attempt_id, []).append(
                {
                    "receipt_sha256": digest,
                    "run_report": path.name,
                    "run_report_sha256": shell.sha256_file(path),
                }
            )
    return anchors


def _check_attempt(
    attempt: Path,
    campaign: dict[str, Any],
    case: dict[str, Any],
    campaign_sha: str,
    anchors: dict[str, list[dict[str, str]]],
) -> dict[str, Any]:
    receipt_sha = shell.sha256_file(attempt / "receipt.json")
    anchor = anchors.get(attempt.name, [])
    if len(anchor) != 1 or anchor[0]["receipt_sha256"] != receipt_sha:
        raise ValidationError("receipt is unanchored, changed, or ambiguously anchored in original run reports")
    receipt = _read_json(attempt / "receipt.json")
    if (
        receipt.get("schema_version") != "orca-validation-attempt-1.0"
        or receipt.get("evidence_kind") != "engine_process_receipt"
    ):
        raise ValidationError("not an engine execution receipt")
    if (
        receipt.get("campaign_sha256") != campaign_sha
        or receipt.get("case_id") != case["id"]
        or receipt.get("protocol_sha256") != campaign["protocol_sha256"]
    ):
        raise ValidationError("old or unrelated attempt identity")
    artifacts = receipt.get("artifacts")
    if not isinstance(artifacts, dict) or not {
        "job.inp",
        "job.out",
        "job.stderr",
        "authorization/manifest.json",
        "reservation.json",
    } <= set(artifacts):
        raise ValidationError("raw evidence artifact manifest is incomplete")
    if artifacts != _artifact_hashes(attempt):
        raise ValidationError("raw evidence SHA-256 mismatch or unregistered artifact")
    date_errors: list[str] = []
    started_at = shell.parse_timestamp(receipt.get("started_at"), "receipt.started_at", date_errors)
    finished_at = shell.parse_timestamp(receipt.get("finished_at"), "receipt.finished_at", date_errors)
    if (
        date_errors
        or started_at is None
        or finished_at is None
        or finished_at < started_at
        or started_at > datetime.now(UTC)
    ):
        raise ValidationError("execution timestamps are missing, reversed or in the future")
    manifest = _reviewed_manifest(
        attempt / "authorization/manifest.json",
        campaign,
        case,
        campaign_sha,
        attempt / "authorization",
        execution_time=started_at,
    )
    if receipt.get("manifest_sha256") != shell.manifest_sha256(manifest) or receipt.get(
        "argv"
    ) != job_scripts.execution_argv(manifest):
        raise ValidationError("execution command does not match the reviewed manifest")
    expected_input = shell.sha256_bytes(input_text(case).encode())
    if (
        any(receipt.get(key) != expected_input for key in ("input_sha256_before", "input_sha256_after"))
        or artifacts["job.inp"] != expected_input
    ):
        raise ValidationError("executed input identity differs from the protocol")
    if any(
        receipt.get(key) != campaign["engine"]["executable_sha256"]
        for key in ("executable_sha256_before", "executable_sha256_after")
    ):
        raise ValidationError("engine executable changed around execution")
    runtime = receipt.get("runtime_identity")
    if (
        not isinstance(runtime, dict)
        or runtime.get("engine_sha256") != campaign["engine"]["executable_sha256"]
        or runtime.get("engine_version_expected") != campaign["engine"]["expected_version"]
        or runtime.get("mpi_identity_declared") != campaign["engine"]["mpi_identity"]
        or runtime.get("thread_environment") != THREADS
    ):
        raise ValidationError("runtime build/environment identity is incomplete or inconsistent")
    if runtime.get("system") not in {"Linux", "Windows"} or not runtime.get("host") or not runtime.get("machine"):
        raise ValidationError("runtime site/platform identity is missing")
    if receipt.get("nprocs_requested") != case["nprocs"]:
        raise ValidationError("requested process count differs from the signed case")
    if (
        not _finite(receipt.get("wall_s"))
        or receipt["wall_s"] < 0
        or not _finite(receipt.get("allocated_core_hours"))
        or abs(receipt["allocated_core_hours"] - case["nprocs"] * receipt["wall_s"] / 3600) > 1e-12
    ):
        raise ValidationError("elapsed time or allocated core-hour accounting is invalid")
    if (
        receipt.get("engine_invoked") is not True
        or receipt.get("timed_out") is not False
        or receipt.get("process_error") is not None
        or receipt.get("evidence_errors")
        or type(receipt.get("returncode")) is not int
    ):
        raise ValidationError("engine not run, timed out, or failed to produce a process exit code")
    if receipt["returncode"] < 0:
        raise ValidationError("engine was terminated by an operating-system signal")
    if receipt["wall_s"] > case["timeout_s"] + 15:
        raise ValidationError("elapsed wall time exceeds the case timeout allowance")
    gradient_path = attempt / "job.engrad" if case["task"] == "EnGrad" else None
    if gradient_path is not None and "job.engrad" not in artifacts:
        raise ValidationError("raw .engrad evidence is missing")
    parsed = orca_output.parse(attempt / "job.out", task=case["task"], engrad_path=gradient_path)
    if (
        parsed["source_complete"] is not True
        or parsed["source_sha256"] != artifacts["job.out"]
        or parsed["job_count"] != 1
    ):
        raise ValidationError("output is incomplete, changed, or contains more than one invocation")
    if parsed["engine_version"] != campaign["engine"]["expected_version"]:
        raise ValidationError("observed engine version differs from the reviewed exact version")
    errors: list[str] = []
    state = "PASS"
    expected_failure = case["expected_failure"]
    observed_processes = parsed.get("observed_mpi_processes")
    additional_evidence: dict[str, Any] = {}
    if expected_failure is not None:
        reasons = parsed["parser_acceptance_reasons"]
        allowed_failures = (
            {
                "SCF_NOT_CONVERGED",
                "ENGINE_ERROR",
                "NORMAL_TERMINATION_MISSING",
                "SCF_CONVERGENCE_MISSING",
                "FINAL_JOB_ENERGY_MISSING",
            }
            if expected_failure == "SCF_NOT_CONVERGED"
            else {"GEOMETRY_NOT_CONVERGED", "GEOMETRY_CONVERGENCE_MISSING"}
        )
        explicit = (
            parsed.get("scf_failure_observed")
            if expected_failure == "SCF_NOT_CONVERGED"
            else parsed.get("geometry_failure_observed")
        )
        if (
            expected_failure not in reasons
            or explicit is not True
            or parsed["parser_accepted"]
            or parsed.get("infrastructure_failures")
            or set(reasons) - allowed_failures
        ):
            state = "INCONCLUSIVE"
            errors.append("the expected negative-control failure did not occur")
        elif expected_failure == "GEOMETRY_NOT_CONVERGED" and (
            parsed["normal_termination"] is not True
            or parsed["electronic_converged"] is not True
            or parsed["fatal_marker"] is not None
            or receipt["returncode"] != 0
        ):
            state = "INCONCLUSIVE"
            errors.append("geometry negative control also failed another stage")
    else:
        if receipt["returncode"] != 0:
            errors.append("positive case has nonzero process exit status")
        if not parsed["parser_accepted"]:
            errors.extend(parsed["parser_acceptance_reasons"])
        expected_symbols = [atom[0] for atom in case["atoms_angstrom"]]
        if parsed["atom_count"] != len(expected_symbols) or parsed["atomic_symbols"] != expected_symbols:
            errors.append("output atom count/order does not match input")
        if case["task"] in {"SP", "EnGrad"}:
            coordinates = parsed["final_coordinates_angstrom"]
            if (
                not isinstance(coordinates, list)
                or len(coordinates) != len(expected_symbols)
                or any(
                    len(row) != 3
                    or any(
                        abs(float(value) - float(original)) > 5e-6
                        for value, original in zip(row, atom[1:], strict=True)
                    )
                    for row, atom in zip(coordinates or [], case["atoms_angstrom"], strict=True)
                )
            ):
                errors.append("single-point/gradient geometry does not match input")
        if case["task"] == "EnGrad":
            engrad = parsed.get("engrad") or {}
            z = [orca_preflight.ATOMIC_NUMBERS[symbol.lower()] for symbol in expected_symbols]
            if engrad.get("atomic_numbers") != z or not engrad.get("coordinates_bohr"):
                errors.append("engrad lacks the full atom-order/coordinate evidence")
            if engrad.get("source_sha256") != artifacts.get("job.engrad") or engrad.get("source_complete") is not True:
                errors.append("engrad raw identity is incomplete")
        if case["group"] == "frequency":
            additional_evidence["frequency_artifacts"] = _frequency_files(attempt, artifacts, parsed)
            frequencies = parsed["frequency_cm1"]
            if (
                not isinstance(frequencies, list)
                or len(frequencies) != 9
                or any(value < -20 for value in frequencies)
                or sum(value > 20 for value in frequencies) != 3
            ):
                errors.append(
                    "water frequency spectrum must have nine modes, three positive vibrations and no mode below -20 cm^-1"
                )
        if case["group"] == "open_shell":
            spin = parsed["spin_squared"]
            if not _finite(spin) or abs(spin - 0.75) > 0.1:
                errors.append("OH spin-squared observation fails the predeclared 0.75 +/- 0.1 engineering check")
        if case["group"] == "solvation":
            solvent = parsed.get("solvation") or {}
            if (
                solvent.get("cpcm_observed") is not True
                or str(solvent.get("solvent", "")).upper() != "WATER"
                or not _finite(solvent.get("epsilon"))
                or solvent["epsilon"] <= 1
                or solvent.get("smd_observed") is not False
            ):
                errors.append("actual CPCM water output was not observed outside the input echo")
        if errors:
            state = "FAILED"
        elif case["nprocs"] == 2 and observed_processes is None:
            state = "INCONCLUSIVE"
            errors.append("PAL2 was requested but two actual MPI processes were not observed in raw output")
    if observed_processes is not None and observed_processes != case["nprocs"]:
        state = "FAILED"
        errors.append("observed MPI process count differs from the reviewed allocation")
    return {
        "case_id": case["id"],
        "attempt": str(attempt),
        "state": state,
        "errors": errors,
        "receipt_sha256": shell.sha256_file(attempt / "receipt.json"),
        "receipt_consistency_anchor": anchor[0],
        "execution_authenticity": "requires independent evidence review; hashes alone are not authentication",
        "raw_artifact_sha256": artifacts,
        "observed": parsed,
        "process": {key: receipt[key] for key in ("returncode", "wall_s", "cpu_time_s", "allocated_core_hours")},
        "nprocs_requested": case["nprocs"],
        "nprocs_observed": parsed.get("observed_mpi_processes"),
        "additional_evidence": additional_evidence,
        "runtime_identity": runtime,
    }


def numerical_checks(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare raw-derived observations; no absolute energy reference is invented."""
    checks: dict[str, Any] = {}
    repeat_ids = [f"water-sp-{group}-r{repeat}" for group in ("serial", "pal2") for repeat in range(1, 4)]
    if all(case_id in results and results[case_id]["state"] == "PASS" for case_id in repeat_ids):
        values = [results[case_id]["observed"]["energy_hartree"] for case_id in repeat_ids]
        if all(_finite(value) for value in values):
            span = max(values) - min(values)
            if not _finite(span):
                raise ValidationError("parallel energy span exceeds the finite range")
            checks["parallel_consistency"] = {
                "state": "PASS" if span <= 1e-7 else "FAILED",
                "energy_hartree": values,
                "max_span_hartree": span,
                "threshold_hartree": 1e-7,
                "input_identity": "serial and PAL2 raw hashes differ; declared scientific settings are identical",
            }
    gradient_ids = [
        f"water-fd-a{atom}-{axis}-{sign}" for atom in range(3) for axis in "xyz" for sign in ("minus", "plus")
    ]
    if all(case_id in results and results[case_id]["state"] == "PASS" for case_id in ["water-gradient", *gradient_ids]):
        gradients = results["water-gradient"]["observed"]["gradients"]["values"]
        if (
            isinstance(gradients, list)
            and len(gradients) == 3
            and all(isinstance(row, list) and len(row) == 3 for row in gradients)
        ):
            differences: list[dict[str, Any]] = []
            for atom in range(3):
                for axis_index, axis in enumerate("xyz"):
                    minus = results[f"water-fd-a{atom}-{axis}-minus"]["observed"]["energy_hartree"]
                    plus = results[f"water-fd-a{atom}-{axis}-plus"]["observed"]["energy_hartree"]
                    analytic = gradients[atom][axis_index]
                    if not all(_finite(value) for value in (minus, plus, analytic)):
                        raise ValidationError("nonfinite energy or gradient cannot enter finite differences")
                    derivative = (plus - minus) / (2e-3)
                    error = abs(derivative - analytic)
                    if not _finite(derivative) or not _finite(error):
                        raise ValidationError("finite difference or gradient error exceeds the finite range")
                    differences.append(
                        {
                            "atom_index": atom,
                            "axis": axis,
                            "analytic_hartree_per_bohr": analytic,
                            "finite_difference_hartree_per_bohr": derivative,
                            "abs_error": error,
                        }
                    )
            maximum = max(item["abs_error"] for item in differences)
            checks["gradient_finite_difference"] = {
                "state": "PASS" if maximum <= 5e-5 else "FAILED",
                "step_bohr": 1e-3,
                "threshold_hartree_per_bohr": 5e-5,
                "max_abs_error": maximum,
                "components": differences,
            }
    return checks


def _descriptive_timing(results: dict[str, dict[str, Any]], checks: dict[str, Any]) -> dict[str, Any] | None:
    if checks.get("parallel_consistency", {}).get("state") != "PASS":
        return None
    report: dict[str, Any] = {
        "qualification": "UNQUALIFIED",
        "meaning": "descriptive local timings after three-repeat numerical equivalence",
        "raw_input_hashes_are_distinct": True,
        "speedup_claim_accepted": False,
    }
    for group in ("serial", "pal2"):
        records = [results[f"water-sp-{group}-r{repeat}"] for repeat in range(1, 4)]
        values = [record["process"]["wall_s"] for record in records]
        quartiles = statistics.quantiles(values, n=4, method="inclusive")
        report[group] = {
            "n": 3,
            "wall_s": values,
            "median_wall_s": statistics.median(values),
            "q1_wall_s": quartiles[0],
            "q3_wall_s": quartiles[2],
            "iqr_wall_s": quartiles[2] - quartiles[0],
            "allocated_core_hours": [record["process"]["allocated_core_hours"] for record in records],
            "input_sha256": [record["raw_artifact_sha256"]["job.inp"] for record in records],
        }
    return report


def assess(campaign_path: Path, *, attempt: Path | None = None) -> dict[str, Any]:
    """Rehash and reparse raw attempts. Saved parser JSON is never an input."""
    campaign_path = Path(campaign_path).resolve()
    root = campaign_path.parent
    errors: list[str] = []
    observations: list[dict[str, Any]] = []
    results: dict[str, dict[str, Any]] = {}
    checks: dict[str, Any] = {}
    missing: list[str] = []
    timing = None
    state = "NOT_RUN"
    try:
        campaign, campaign_sha = validate_campaign(campaign_path)
        cases = {case["id"]: case for case in campaign["protocol"]["cases"]}
        anchors = _receipt_anchors(root, campaign_sha)
        directory = (Path(attempt) if attempt is not None else root / "attempts").resolve()
        directory.relative_to((root / "attempts").resolve())
        if directory != (root / "attempts").resolve() and not (directory / "receipt.json").is_file():
            raise ValidationError("--attempt must identify one attempt or the campaign's complete attempts directory")
        paths = (
            [directory]
            if (directory / "receipt.json").is_file()
            else sorted(directory.iterdir())
            if directory.exists()
            else []
        )
        for path in paths:
            try:
                if not path.is_dir() or path.is_symlink():
                    raise ValidationError("unrecognized evidence entry")
                raw = _read_json(path / "receipt.json")
                case_id = raw.get("case_id")
                if not isinstance(case_id, str) or case_id not in cases:
                    raise ValidationError("unknown attempt case")
                result = _check_attempt(path, campaign, cases[case_id], campaign_sha, anchors)
                observations.append(result)
                if case_id in results:
                    errors.append(f"multiple attempts for {case_id}; automatic selection is forbidden")
                else:
                    results[case_id] = result
            except (ValidationError, OSError, ValueError, TypeError, KeyError) as exc:
                errors.append(f"{path.name}: {exc}")
        missing = [case_id for case_id in cases if case_id not in results]
        if results:
            identities = {shell.sha256_object(result["runtime_identity"]) for result in results.values()}
            if len(identities) != 1:
                errors.append("attempts do not share one build, hardware and site identity")
            checks = numerical_checks(results)
            if not errors and not any(result["state"] == "FAILED" for result in results.values()):
                timing = _descriptive_timing(results, checks)
        if (
            errors
            or any(result["state"] == "FAILED" for result in results.values())
            or any(check["state"] == "FAILED" for check in checks.values())
        ):
            state = "FAILED"
        elif not paths:
            state = "NOT_RUN"
        elif (
            missing
            or any(result["state"] == "INCONCLUSIVE" for result in results.values())
            or set(checks) != {"parallel_consistency", "gradient_finite_difference"}
        ):
            state = "INCONCLUSIVE"
        else:
            state = "PASS"
    except (ValidationError, OSError, ValueError, TypeError, KeyError) as exc:
        errors.append(str(exc))
        state = "FAILED"
    return _save_report(
        root,
        "assessment",
        {
            "state": state,
            "errors": errors,
            "missing_cases": missing,
            "case_results": observations,
            "numerical_checks": checks,
            "descriptive_timing": timing,
            "scientific_acceptance": "PENDING",
            "public_support_level": "L2_VALIDATED_ADAPTER",
            "performance_qualification": "UNQUALIFIED",
            "public_L3_registered": False,
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_args = commands.add_parser("prepare")
    prepare_args.add_argument("--out", required=True, type=Path)
    prepare_args.add_argument("--orca-executable")
    prepare_args.add_argument("--engine-version")
    prepare_args.add_argument("--mpi-identity")
    run_args = commands.add_parser("run")
    run_args.add_argument("--campaign", required=True, type=Path)
    run_args.add_argument("--case", dest="case_id")
    assess_args = commands.add_parser("assess")
    assess_args.add_argument("--campaign", required=True, type=Path)
    assess_args.add_argument("--attempt", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            report = prepare(
                args.out,
                orca_executable=args.orca_executable,
                engine_version=args.engine_version,
                mpi_identity=args.mpi_identity,
            )
        elif args.command == "run":
            report = run(args.campaign, case_id=args.case_id)
        else:
            report = assess(args.campaign, attempt=args.attempt)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return 0 if report.get("ok") is True or report.get("state") in {"PASS", "COMPLETED"} else 2
    except (ValidationError, OSError, ValueError, TypeError, KeyError) as exc:
        errors = [str(exc)]
        if args.command == "run":
            errors.append(
                "The run report could not be completed; engine invocation count is unknown. "
                "Inspect preserved attempt receipts and raw outputs. A reservation alone does not prove launch."
            )
        print(
            json.dumps(
                {"state": "FAILED", "errors": errors, "engine_invocations": None if args.command == "run" else 0},
                indent=2,
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
