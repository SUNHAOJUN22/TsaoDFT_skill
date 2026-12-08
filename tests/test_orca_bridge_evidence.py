"""Synthetic ORCA bridge adversarial regressions; no real-engine evidence."""

from __future__ import annotations

import copy
import importlib.util
import json
from importlib.machinery import ModuleSpec
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).parents[1]
SCRIPTS = ROOT / "skills/tsao-dft-hpc-provenance/scripts"


def load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location("orca_bridge_test_" + name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bridge = load("benchmark_bridge")
orca = load("orca_output")
SCHEMA = json.loads((SCRIPTS.parent / "templates/benchmark-result.schema.json").read_text())
METRICS = {"wall_time_s": 1.0, "cpu_time_s": 0.8, "peak_host_memory_mb": 100.0, "io_bytes": 1024}
HEADER = "# SYNTHETIC TEST ONLY / NOT SCIENTIFIC DATA\nProgram Version 6.1.0\n"
GEOMETRY = "Number of atoms 3\nCARTESIAN COORDINATES (ANGSTROEM)\n---\nO 0 0 0\nH 0 0 1\nH 1 0 0\n\n"
OUTPUT = (
    HEADER
    + "INPUT FILE\n| 1> ! HF def2-SVP EnGrad\n****END OF INPUT****\n"
    + GEOMETRY
    + "SCF CONVERGED AFTER 5 CYCLES\nFINAL SINGLE POINT ENERGY -76.125\nORCA TERMINATED NORMALLY\n"
)
GRADIENT = (
    "# SYNTHETIC TEST ONLY / NOT SCIENTIFIC DATA\n3\n-76.125\n"
    "0.001\n0.002\n0.003\n0\n0\n0\n-0.001\n-0.002\n-0.003\n"
    "8 0 0 0\n1 0 0 1.889726124626\n1 1.889726124626 0 0\n"
)


@pytest.fixture
def case(tmp_path: Path) -> dict[str, Any]:
    run = tmp_path / "run"
    run.mkdir()
    output = run / "job.out"
    output.write_text(OUTPUT)
    gradient = run / "job.engrad"
    gradient.write_text(GRADIENT)
    (tmp_path / "job.inp").write_text("# SYNTHETIC INPUT IDENTITY ONLY\n")
    parsed = orca.parse(output, task="engrad", engrad_path=gradient)
    assert parsed["parser_accepted"] is True
    return {"root": tmp_path, "output": output, "gradient": gradient, "parsed": parsed}


def record(case: dict[str, Any], *, metrics: dict[str, Any] | None = None, engine: str = "orca") -> dict[str, Any]:
    return bridge.build_record(
        engine,
        case["parsed"],
        {
            "input": "job.inp",
            "executable": "/synthetic/orca",
            "scheduler": "local",
            "resources": {"nodes": 1, "tasks_per_node": 1, "cpus_per_task": 1},
            "acceleration": {"benchmark_plan_id": "PLAN-SYNTHETIC", "build_fingerprint_id": "BUILD-SYNTHETIC"},
        },
        {
            "method_fingerprint_id": "MF-SYNTHETIC",
            "model_chemistry": {"method": "HF", "basis_or_pseudopotential": "def2-SVP"},
            "numerics": {"tightscf": True},
        },
        case["root"],
        case["output"],
        "orca-cpu",
        "scientific-reference",
        1,
        runtime={
            "site_id": "SITE-SYNTHETIC",
            "hardware_fingerprint_id": "HW-SYNTHETIC",
            "run_id": "RUN-SYNTHETIC",
            "exit_status": "0",
        },
        scheduler_metrics=METRICS if metrics is None else metrics,
    )


def rejected(value: dict[str, Any]) -> None:
    assert value["scientific"]["parser_accepted"] is False
    assert value["evidence_source"]["kind"] == "imported-unverified"
    assert any("ORCA force evidence" in entry for entry in value["evidence_source"]["missing_fields"])
    assert len(value["artifacts"]) == 1


def test_complete_engrad_is_reparsed_and_included_as_an_artifact(case: dict[str, Any]) -> None:
    value = record(case)
    assert value["scientific"]["parser_accepted"] is True
    assert value["evidence_source"]["missing_fields"] == []
    assert value["evidence_source"]["kind"] == "real-engine"  # Classification contract; fixture remains synthetic.
    assert value["artifacts"] == [
        {"path": "run/job.out", "sha256": bridge.sha256_file(case["output"])},
        {"path": "run/job.engrad", "sha256": bridge.sha256_file(case["gradient"])},
    ]
    assert value["scientific"]["results"]["forces_ev_per_angstrom"][0] < 0
    Draft202012Validator(SCHEMA).validate(value)


def test_deleted_gradient_cannot_reuse_saved_force_summary(case: dict[str, Any]) -> None:
    case["gradient"].unlink()
    rejected(record(case))


@pytest.mark.parametrize(
    "replacement", [GRADIENT.replace("0.001", "0.011"), GRADIENT[:80], GRADIENT.replace("-76.125", "-77.125")]
)
def test_changed_truncated_or_wrong_energy_gradient_is_rejected(case: dict[str, Any], replacement: str) -> None:
    case["gradient"].write_text(replacement)
    rejected(record(case))


@pytest.mark.parametrize(
    "name",
    [
        None,
        42,
        "job.out",
        "../job.engrad",
        "/tmp/job.engrad",
        "other/job.engrad",
        r"other\job.engrad",
        "C:job.engrad",
        "bad\n.engrad",
        "bad\x7f.engrad",
    ],
)
def test_gradient_path_is_a_restricted_sibling_filename(case: dict[str, Any], name: Any) -> None:
    case["parsed"]["engrad"]["source_artifact"]["path"] = name
    rejected(record(case))


def test_same_directory_symlink_does_not_substitute_gradient(case: dict[str, Any]) -> None:
    target = case["gradient"].with_name("other.engrad")
    case["gradient"].rename(target)
    case["gradient"].symlink_to(target)
    rejected(record(case))


def test_output_and_gradient_must_stay_inside_artifact_root(case: dict[str, Any]) -> None:
    case["root"] = case["root"] / "isolated"
    case["root"].mkdir()
    rejected(record(case))


@pytest.mark.parametrize(
    "change", ["absent", "incomplete", "unaccepted", "no_metadata", "bad_digest", "missing_digest", "unsupported_task"]
)
def test_rich_gradient_metadata_is_required(case: dict[str, Any], change: str) -> None:
    parsed = case["parsed"]
    if change == "absent":
        parsed["engrad"] = None
    elif change == "incomplete":
        parsed["engrad"]["source_complete"] = False
    elif change == "unaccepted":
        parsed["engrad"]["parser_accepted"] = False
    elif change == "no_metadata":
        parsed["engrad"]["source_artifact"] = None
    elif change == "unsupported_task":
        parsed["task"] = "tddft"
    else:
        parsed["engrad"]["source_artifact"]["sha256"] = None if change == "missing_digest" else "G" * 64
    rejected(record(case))


@pytest.mark.parametrize("change", ["count", "unit", "forces", "bytes"])
def test_saved_gradient_observations_cannot_override_raw_data(case: dict[str, Any], change: str) -> None:
    gradient = copy.deepcopy(case["parsed"]["engrad"])
    case["parsed"]["engrad"] = gradient
    if change == "count":
        gradient["atom_count"] = 1
    elif change == "unit":
        gradient["forces"]["unit"] = "hartree/bohr"
    elif change == "forces":
        gradient["forces"]["values"][0] *= -1
    else:
        gradient["source_bytes"] -= 1
    rejected(record(case))


@pytest.mark.parametrize("change", ["force", "unit", "count", "source_incomplete", "empty_forces"])
def test_supplied_main_observables_must_match_reparsed_gradient(case: dict[str, Any], change: str) -> None:
    parsed = case["parsed"]
    parsed["forces"] = copy.deepcopy(parsed["forces"])
    if change == "force":
        parsed["forces"]["values"][0] += 1
    elif change == "unit":
        parsed["forces"]["unit"] = "hartree/bohr"
    elif change == "count":
        parsed["atom_count"] = 1
    elif change == "empty_forces":
        parsed["forces"]["values"] = []
    else:
        parsed["source_complete"] = False
    rejected(record(case))


@pytest.mark.parametrize("metadata", [None, ["not metadata"], {"sha256": "0" * 64}])
def test_main_output_binding_is_still_required(case: dict[str, Any], metadata: Any) -> None:
    case["parsed"]["source_artifact"] = metadata
    rejected(record(case))


def test_unsupported_raw_task_cannot_be_overridden_by_saved_accepted_json(case: dict[str, Any]) -> None:
    case["output"].write_text(OUTPUT.replace("****END OF INPUT****", "| 2> %tddft nroots 3 end\n****END OF INPUT****"))
    case["parsed"]["source_artifact"]["sha256"] = bridge.sha256_file(case["output"])
    rejected(record(case))


def test_raw_geometry_mismatch_is_not_authorized_by_main_output_digest(case: dict[str, Any]) -> None:
    case["gradient"].write_text(GRADIENT.replace("8 0 0 0", "1 0 0 0"))
    case["parsed"]["engrad"]["source_artifact"]["sha256"] = bridge.sha256_file(case["gradient"])
    rejected(record(case))


def test_count_and_energy_only_gradient_does_not_certify_atom_order(case: dict[str, Any]) -> None:
    case["gradient"].write_text(GRADIENT.split("8 0 0 0", 1)[0])
    case["parsed"] = orca.parse(case["output"], task="engrad", engrad_path=case["gradient"])
    assert case["parsed"]["parser_accepted"] is True  # Parser preserves the documented reduced format.
    rejected(record(case))  # Formal bridge needs atom-order and coordinate binding.


@pytest.mark.parametrize("spec", [None, ModuleSpec("no_loader", None)])
def test_parser_unavailable_never_uses_saved_force_summary(
    case: dict[str, Any], monkeypatch: pytest.MonkeyPatch, spec: Any
) -> None:
    monkeypatch.setattr(bridge.importlib.util, "spec_from_file_location", lambda *args: spec)
    rejected(record(case))


def test_sp_only_record_does_not_require_an_engrad(case: dict[str, Any]) -> None:
    case["output"].write_text(OUTPUT.replace("EnGrad", "SP"))
    case["parsed"] = orca.parse(case["output"], task="sp")
    case["gradient"].unlink()
    value = record(case)
    assert value["scientific"]["parser_accepted"] is True
    assert value["scientific"]["results"]["forces_ev_per_angstrom"] is None
    assert len(value["artifacts"]) == 1


def test_unknown_measurements_remain_null_and_fail_qualification_schema(case: dict[str, Any]) -> None:
    value = record(case, metrics={"wall_time_s": 1.0})
    assert value["scientific"]["parser_accepted"] is True
    assert value["evidence_source"]["kind"] == "imported-unverified"
    errors = list(Draft202012Validator(SCHEMA).iter_errors(value))
    for key in ("cpu_time_s", "peak_host_memory_mb", "io_bytes"):
        assert value["performance"][key] is None
        assert f"performance.{key} is unavailable or invalid" in value["evidence_source"]["missing_fields"]
        assert any(list(error.absolute_path) == ["performance", key] for error in errors)


@pytest.mark.parametrize("invalid", [True, "3", -1, float("inf"), float("nan"), 10**400])
def test_invalid_measurements_do_not_claim_real_engine_evidence(case: dict[str, Any], invalid: Any) -> None:
    value = record(
        case, metrics={**METRICS, "cpu_time_s": invalid, "peak_host_memory_mb": invalid, "io_bytes": invalid}
    )
    assert value["evidence_source"]["kind"] == "imported-unverified"
    assert all(value["performance"][key] is None for key in ("cpu_time_s", "peak_host_memory_mb", "io_bytes"))


def test_fractional_bytes_are_not_silently_truncated(case: dict[str, Any]) -> None:
    value = record(case, metrics={**METRICS, "io_bytes": 1.5})
    assert value["performance"]["io_bytes"] is None
    assert value["evidence_source"]["kind"] == "imported-unverified"


def test_explicit_zero_measurements_are_preserved(case: dict[str, Any]) -> None:
    value = record(case, metrics={"wall_time_s": 1.0, "cpu_time_s": 0, "peak_host_memory_mb": 0, "io_bytes": 0})
    assert value["evidence_source"]["missing_fields"] == []
    assert all(value["performance"][key] == 0 for key in ("cpu_time_s", "peak_host_memory_mb", "io_bytes"))


def test_other_engine_legacy_measurement_behavior_is_unchanged(case: dict[str, Any]) -> None:
    case["parsed"]["engine"] = "vasp"
    value = record(case, metrics={"wall_time_s": 1.0}, engine="vasp")
    assert value["scientific"]["parser_accepted"] is True
    assert value["evidence_source"]["missing_fields"] == []
    assert len(value["artifacts"]) == 1
    assert all(value["performance"][key] == 0 for key in ("cpu_time_s", "peak_host_memory_mb", "io_bytes"))
