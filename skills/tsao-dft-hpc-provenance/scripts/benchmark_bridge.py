#!/usr/bin/env python3
"""Bridge parser, runtime, scheduler and reviewed manifests into benchmark-result records."""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from benchmark_contract import decode_json, decode_yaml  # noqa: E402 -- standalone Skill import contract
from shell_contract import sha256_file  # noqa: E402 -- standalone Skill import contract


def load_mapping(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".json":
        value = decode_json(path.read_text(encoding="utf-8"))
    else:
        value = decode_yaml(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} root must be a mapping")
    return value


def parse_key_value(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            result[key.strip()] = value.strip()
    return result


def parse_gpu_inventory(path: Path | None) -> list[dict[str, str]]:
    if path is None or not path.is_file():
        return []
    rows: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) >= 4:
            rows.append(
                {
                    "name": fields[0],
                    "uuid": fields[1],
                    "pci_bus_id": fields[2],
                    "driver_version": fields[3],
                    "memory_total": fields[4] if len(fields) > 4 else "",
                }
            )
    return rows


def parse_exit_status(source: dict[str, Any], key: str, label: str, missing: list[str]) -> tuple[int | None, bool]:
    """Parse an externally reported process status without coercion or guessing."""

    value = source.get(key)
    if value is None:
        return None, False
    if isinstance(value, bool):
        missing.append(f"{label} is not an integer")
        return None, True
    if isinstance(value, int):
        return value, False
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value):
        try:
            return int(value), False
        except ValueError:
            pass
    missing.append(f"{label} is not an integer")
    return None, True


def _artifact_path(artifact_root: Path, output_artifact: Path, missing: list[str]) -> tuple[Path, str]:
    root = artifact_root.resolve()
    source = output_artifact.resolve() if output_artifact.is_absolute() else (root / output_artifact).resolve()
    try:
        relative = source.relative_to(root).as_posix()
    except ValueError:
        missing.append("output artifact escapes artifact root")
        return source, output_artifact.name
    return source, relative


def _orca_force_artifact(
    parser_result: dict[str, Any], artifact_root: Path, source_path: Path, missing: list[str]
) -> dict[str, str] | None:
    """Bind imported ORCA forces to the complete, unchanged sibling .engrad."""
    try:
        gradient = parser_result.get("engrad")
        if (
            not isinstance(gradient, dict)
            or gradient.get("source_complete") is not True
            or gradient.get("parser_accepted") is not True
        ):
            raise ValueError("complete, accepted rich .engrad metadata is required")
        metadata = gradient.get("source_artifact")
        if not isinstance(metadata, dict):
            raise ValueError(".engrad source artifact metadata is required")
        name = metadata.get("path")
        if (
            not isinstance(name, str)
            or not name.lower().endswith(".engrad")
            or any(character in name for character in "/\\:")
            or any(ord(character) < 32 or ord(character) == 127 for character in name)
        ):
            raise ValueError(".engrad path must be a plain sibling filename")
        digest = metadata.get("sha256")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError(".engrad source SHA-256 is missing or invalid")
        path = source_path.parent / name
        resolved = path.resolve()
        relative = resolved.relative_to(artifact_root.resolve()).as_posix()
        if path.is_symlink() or resolved.parent != source_path.parent or not resolved.is_file():
            raise ValueError(".engrad must exist beside the output without a symlink")
        task = parser_result.get("task")
        if task not in ("sp", "engrad", "opt", "freq", "optfreq"):
            raise ValueError("rich parser task is unavailable or unsupported")
        module_path = Path(__file__).with_name("orca_output.py")
        spec = importlib.util.spec_from_file_location("tsao_orca_bridge_evidence", module_path)
        if spec is None or spec.loader is None:
            raise ValueError("ORCA parser implementation is unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        # Reparse both sources so even a forged summary cannot certify forces
        # from another energy, geometry, task, or incomplete/unsupported output.
        observed: dict[str, Any] = module.parse(source_path, task=task, engrad_path=resolved)
        observed_gradient = observed.get("engrad") or {}
        if observed.get("source_complete") is not True or observed.get("parser_accepted") is not True:
            raise ValueError("raw ORCA output/.engrad does not pass the task parser")
        if (
            not observed_gradient.get("atomic_numbers")
            or not observed_gradient.get("coordinates_bohr")
            or not observed.get("final_coordinates_angstrom")
        ):
            raise ValueError("full .engrad atom-order/coordinate evidence is required")
        output_metadata = parser_result.get("source_artifact")
        if (
            not isinstance(output_metadata, dict)
            or observed.get("source_sha256") != output_metadata.get("sha256")
            or observed_gradient.get("source_sha256") != digest
        ):
            raise ValueError("raw output/.engrad SHA-256 does not match imported metadata")
        gradient_fields = (
            "source_sha256",
            "source_bytes",
            "source_complete",
            "parser_accepted",
            "atom_count",
            "energy_hartree",
            "gradients",
            "forces",
            "atomic_numbers",
            "coordinates_bohr",
        )
        if any(gradient.get(key) != observed_gradient.get(key) for key in gradient_fields):
            raise ValueError(".engrad observations differ from the complete raw artifact")
        main_fields = (
            "source_complete",
            "atom_count",
            "energy",
            "energy_hartree",
            "forces",
            "gradients",
            "atomic_symbols",
            "final_coordinates_angstrom",
        )
        if any(parser_result.get(key) != observed.get(key) for key in main_fields):
            raise ValueError("supplied ORCA observables differ from the bound raw output/.engrad")
        return {"path": relative, "sha256": digest}
    except (OSError, ValueError) as exc:
        missing.append(f"ORCA force evidence: {exc}")
        return None


def _orca_measurement(
    metrics: dict[str, Any], key: str, missing: list[str], *, integer: bool = False
) -> float | int | None:
    """Unmeasured ORCA runtime quantities remain null, never synthetic zero."""
    value = metrics.get(key)
    try:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
            or (integer and not isinstance(value, int))
        ):
            raise ValueError("a finite nonnegative measurement is required")
        return value if integer else float(value)
    except (ValueError, OverflowError):
        missing.append(f"performance.{key} is unavailable or invalid")
        return None


def build_record(
    engine: str,
    parser_result: dict[str, Any],
    manifest: dict[str, Any],
    method_fingerprint: dict[str, Any],
    artifact_root: Path,
    output_artifact: Path,
    candidate_id: str,
    role: str,
    repeat_index: int,
    runtime: dict[str, str] | None = None,
    scheduler_metrics: dict[str, Any] | None = None,
    gpu_inventory: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    runtime = runtime or {}
    scheduler_metrics = scheduler_metrics or {}
    gpu_inventory = gpu_inventory or []
    missing: list[str] = []
    resources = manifest.get("resources") or {}
    acceleration = manifest.get("acceleration") or {}
    model = method_fingerprint.get("model_chemistry") or {}
    numerics = method_fingerprint.get("numerics") or {}
    source_path, relative_output = _artifact_path(artifact_root, output_artifact, missing)
    output_path_valid = "output artifact escapes artifact root" not in missing
    artifact_present = source_path.is_file()
    if not artifact_present:
        missing.append("output artifact")
        artifact_sha = "0" * 64
        artifact_size_bytes = None
    else:
        artifact_sha = sha256_file(source_path)
        artifact_size_bytes = source_path.stat().st_size
    parser_binding_valid = output_path_valid and artifact_present
    parser_source_artifact = parser_result.get("source_artifact")
    if not isinstance(parser_source_artifact, dict):
        parser_binding_valid = False
        missing.append("parser source artifact metadata is unavailable")
    else:
        parser_source_sha = parser_source_artifact.get("sha256")
        if not isinstance(parser_source_sha, str) or re.fullmatch(r"[0-9a-f]{64}", parser_source_sha) is None:
            parser_binding_valid = False
            missing.append("parser source artifact SHA-256 is unavailable or invalid")
        elif parser_source_sha != artifact_sha:
            parser_binding_valid = False
            missing.append("parser source artifact SHA-256 does not match output artifact")
        parser_source_size = parser_source_artifact.get("size_bytes")
        if parser_source_size is not None:
            if (
                isinstance(parser_source_size, bool)
                or not isinstance(parser_source_size, int)
                or parser_source_size < 0
            ):
                parser_binding_valid = False
                missing.append("parser source artifact size_bytes is invalid")
            elif artifact_size_bytes is not None and parser_source_size != artifact_size_bytes:
                parser_binding_valid = False
                missing.append("parser source artifact size_bytes does not match output artifact")
    if parser_result.get("engine") != engine:
        parser_binding_valid = False
        missing.append("parser result engine does not match bridge engine")
    engine_version = str(parser_result.get("engine_version") or "MISSING")
    if engine_version == "MISSING":
        missing.append("engine version")
    build_id = str(acceleration.get("build_fingerprint_id") or manifest.get("build_fingerprint_id") or "MISSING")
    if build_id == "MISSING":
        missing.append("build fingerprint")
    site_id = str(runtime.get("site_id") or manifest.get("site_id") or "MISSING")
    if site_id == "MISSING":
        missing.append("site identity")
    hardware_id = str(runtime.get("hardware_fingerprint_id") or "MISSING")
    if hardware_id == "MISSING":
        missing.append("hardware fingerprint")
    run_id = str(runtime.get("run_id") or runtime.get("SLURM_JOB_ID") or scheduler_metrics.get("job_id") or "MISSING")
    if run_id == "MISSING":
        missing.append("run identity")
    gpu_uuids = [row["uuid"] for row in gpu_inventory if row.get("uuid")]
    wall_time = scheduler_metrics.get("wall_time_s") or parser_result.get("elapsed_time_s")
    if wall_time is None:
        missing.append("wall time")
        wall_time = 1.0
    input_path = (artifact_root.resolve() / str(manifest.get("input", ""))).resolve()
    try:
        input_path.relative_to(artifact_root.resolve())
    except ValueError:
        missing.append("input artifact escapes artifact root")
    if not input_path.is_file():
        missing.append("input artifact")
        input_sha = "0" * 64
    else:
        input_sha = sha256_file(input_path)
    energy = (parser_result.get("energy") or {}).get("value")
    forces = (parser_result.get("forces") or {}).get("values")
    stress = (parser_result.get("stress") or {}).get("values")
    artifacts = [{"path": relative_output, "sha256": artifact_sha}]
    if engine == "orca" and forces is not None:
        gradient_artifact = _orca_force_artifact(parser_result, artifact_root, source_path, missing)
        if gradient_artifact is None:
            parser_binding_valid = False
        else:
            artifacts.append(gradient_artifact)
    if engine == "orca":
        cpu_time = _orca_measurement(scheduler_metrics, "cpu_time_s", missing)
        host_memory = _orca_measurement(scheduler_metrics, "peak_host_memory_mb", missing)
        io_bytes = _orca_measurement(scheduler_metrics, "io_bytes", missing, integer=True)
    else:
        cpu_time = float(scheduler_metrics.get("cpu_time_s") or 0.0)
        host_memory = float(scheduler_metrics.get("peak_host_memory_mb") or 0.0)
        io_bytes = int(scheduler_metrics.get("io_bytes") or 0)
    model_identity = {
        "functional": str(model.get("method") or "MISSING"),
        "basis_or_pseudopotential": str(model.get("basis_or_pseudopotential") or "MISSING"),
        "corrections": str(model.get("dispersion_or_corrections") or model.get("corrections") or "none"),
    }
    for key, value in model_identity.items():
        if value == "MISSING":
            missing.append(f"model identity {key}")
    observables = []
    if energy is not None:
        observables.append("energy")
    if forces is not None:
        observables.append("forces")
    if stress is not None:
        observables.append("stress")
    if not observables:
        missing.append("scientific observables")
    gpu_vendor = str(acceleration.get("gpu_vendor") or "none")
    parser_accepted = parser_result.get("parser_accepted") is True and parser_binding_valid
    runtime_exit_status, invalid_runtime_status = parse_exit_status(
        runtime, "exit_status", "runtime.exit_status", missing
    )
    scheduler_exit_status, invalid_scheduler_status = parse_exit_status(
        scheduler_metrics, "exit_status", "scheduler_metrics.exit_status", missing
    )
    if invalid_runtime_status or invalid_scheduler_status:
        exit_status = -1
    elif runtime_exit_status is not None and scheduler_exit_status is not None:
        if runtime_exit_status == scheduler_exit_status:
            exit_status = runtime_exit_status
        else:
            exit_status = -1
            missing.append(
                "runtime.exit_status="
                f"{runtime_exit_status} conflicts with scheduler_metrics.exit_status={scheduler_exit_status}"
            )
    elif runtime_exit_status is not None:
        exit_status = runtime_exit_status
    elif scheduler_exit_status is not None:
        exit_status = scheduler_exit_status
    else:
        exit_status = -1
        missing.append("execution exit_status is unavailable")
    return {
        "schema_version": "1.1",
        "benchmark_plan_id": str(
            acceleration.get("benchmark_plan_id") or manifest.get("benchmark_plan_id") or "MISSING"
        ),
        "candidate_id": candidate_id,
        "role": role,
        "repeat_index": repeat_index,
        "engine": {
            "name": engine,
            "version": engine_version,
            "executable": str(manifest.get("executable") or "MISSING"),
            "build_fingerprint_id": build_id,
        },
        "software": {
            "compiler": str(runtime.get("compiler") or "unknown"),
            "mpi": str(runtime.get("mpi") or "unknown"),
            "openmp_runtime": str(runtime.get("openmp_runtime") or "unknown"),
            "accelerator_runtime": str(runtime.get("accelerator_runtime") or "none"),
        },
        "hardware": {
            "site_id": site_id,
            "hardware_fingerprint_id": hardware_id,
            "cpu_model": str(runtime.get("cpu_model") or "unknown"),
            "cpu_arch": str(runtime.get("cpu_arch") or "other"),
            "nodes": int(resources.get("nodes", 1)),
            "ranks_per_node": int(resources.get("tasks_per_node", 1)),
            "threads_per_rank": int(resources.get("cpus_per_task", 1)),
            "gpu_vendor": gpu_vendor,
            "gpu_model": gpu_inventory[0].get("name") if gpu_inventory else None,
            "gpu_uuids": gpu_uuids,
            "gpu_memory_gb": None,
            "driver_version": gpu_inventory[0].get("driver_version") if gpu_inventory else None,
            "gpu_binding": str(acceleration.get("gpu_bind") or "none"),
        },
        "execution": {
            "scheduler": str(manifest.get("scheduler") or "other"),
            "job_id": str(scheduler_metrics.get("job_id") or run_id),
            "run_id": run_id,
            "site_id": site_id,
            "filesystem": str(runtime.get("filesystem") or "unknown"),
            "scratch_type": str(runtime.get("scratch_type") or "unknown"),
            "timestamp": str(runtime.get("timestamp") or "1970-01-01T00:00:00Z"),
            "exit_status": exit_status,
        },
        "scientific": {
            "input_sha256": input_sha,
            "method_fingerprint_id": str(method_fingerprint.get("method_fingerprint_id") or "MISSING"),
            "model_identity": model_identity,
            "convergence_thresholds": numerics or {"unresolved": True},
            "observable_set": observables or ["missing"],
            "parser_accepted": parser_accepted,
            "parser_status": "ACCEPTED" if parser_accepted else "REJECTED",
            "results": {
                "energy_ev": energy,
                "forces_ev_per_angstrom": forces,
                "stress_gpa": stress,
                "properties": {},
            },
        },
        "performance": {
            "wall_time_s": float(wall_time),
            "cpu_time_s": cpu_time,
            "scf_iterations": parser_result.get("scf_iterations"),
            "peak_host_memory_mb": host_memory,
            "peak_device_memory_mb": None,
            "cpu_utilization_percent": None,
            "gpu_utilization_percent": None,
            "io_bytes": io_bytes,
            "energy_joules": scheduler_metrics.get("energy_joules"),
        },
        "artifacts": artifacts,
        "evidence_source": {
            "kind": "real-engine" if not missing else "imported-unverified",
            "source_id": run_id if run_id != "MISSING" else source_path.name,
            "missing_fields": sorted(set(missing)),
        },
    }


def cli(engine: str) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parser_result", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("method_fingerprint", type=Path)
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--output-artifact", type=Path, required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--role", choices=("scientific-reference", "acceleration-candidate"), required=True)
    parser.add_argument("--repeat-index", type=int, required=True)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--scheduler-metrics", type=Path)
    parser.add_argument("--gpu-inventory", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.repeat_index < 1:
        parser.error("--repeat-index must be positive")
    try:
        record = build_record(
            engine,
            load_mapping(args.parser_result),
            load_mapping(args.manifest),
            load_mapping(args.method_fingerprint),
            args.artifact_root,
            args.output_artifact,
            args.candidate_id,
            args.role,
            args.repeat_index,
            runtime=parse_key_value(args.runtime),
            scheduler_metrics=load_mapping(args.scheduler_metrics) if args.scheduler_metrics else {},
            gpu_inventory=parse_gpu_inventory(args.gpu_inventory),
        )
    except (OSError, ValueError, json.JSONDecodeError, yaml.YAMLError) as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False, indent=2))
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"ok": True, "out": str(args.out), "missing_fields": record["evidence_source"]["missing_fields"]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0
