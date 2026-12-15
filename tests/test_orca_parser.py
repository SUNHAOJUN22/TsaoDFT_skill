"""Synthetic ORCA grammar/error regressions, never real-engine run evidence."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parents[1]
CORE_PATH = ROOT / "skills/tsao-dft-hpc-provenance/scripts/orca_output.py"
CLI = ROOT / "skills/tsao-dft-researcher/scripts/parse_orca.py"
FIXTURES = ROOT / "skills/tsao-dft-researcher/tests/fixtures/orca"


def load(path: Path) -> Any:
    spec = importlib.util.spec_from_file_location("orca_test_" + path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


orca = load(CORE_PATH)
wrapper = load(CLI)
HEADER = "SYNTHETIC SOFTWARE TEST — NOT SCIENTIFIC DATA\n* O   R   C   A *\nProgram Version 6.1.0 - RELEASE -\n"
GEOMETRY = """Number of atoms 3
CARTESIAN COORDINATES (ANGSTROEM)
---------------------------------
O 0.0 0.0 0.0
H 0.0 0.0 1.0
H 1.0 0.0 0.0

"""
ENERGY = "* SCF CONVERGED AFTER 10 CYCLES *\nFINAL SINGLE POINT ENERGY -76.125\n"
END = "****ORCA TERMINATED NORMALLY****\nTOTAL RUN TIME: 0 days 0 hours 1 minutes 2 seconds 300 msec\n"


def echo(route: str) -> str:
    return f"INPUT FILE\n| 1> ! {route}\n| 2> * xyz 0 1\n****END OF INPUT****\n"


def frequency(values: tuple[float, ...] = (0, 0, 0, 0, 0, 0, 1600, 3600, 3700)) -> str:
    return (
        "VIBRATIONAL FREQUENCIES\n--------------------\n"
        + "".join(f"{index}: {value} cm**-1\n" for index, value in enumerate(values))
        + "\nNORMAL MODES\n"
    )


def parsed(tmp_path: Path, body: str, **kwargs: Any) -> dict[str, Any]:
    path = tmp_path / "synthetic.out"
    path.write_bytes(body.encode("utf-8"))
    return orca.parse(path, **kwargs)


def engrad(tmp_path: Path, *, tail: bool = True, energy: str = "-76.125") -> Path:
    path = tmp_path / "synthetic.engrad"
    text = f"# SYNTHETIC SOFTWARE TEST / NOT SCIENTIFIC DATA\n# N\n3\n# Energy Eh\n{energy}\n# gradient Eh/bohr\n"
    text += "0.001\n0.002\n0.003\n0\n0\n0\n-0.001\n-0.002\n-0.003\n"
    if tail:
        text += "# Z X Y Z (bohr)\n8 0 0 0\n1 0 0 1.889726124626\n1 1.889726124626 0 0\n"
    path.write_bytes(text.encode("utf-8"))
    return path


def test_single_point_units_hashes_and_termination(tmp_path: Path) -> None:
    body = HEADER + echo("PBE def2-SVP SP") + GEOMETRY + ENERGY + END
    result = parsed(tmp_path, body)
    assert result["parser_accepted"] is True
    assert result["task"] == "sp"
    assert result["engine_version"] == "6.1.0"
    assert result["scf_iterations"] == 10
    assert result["energy_hartree"] == -76.125
    assert result["energy"]["value"] == pytest.approx(-76.125 * orca.HARTREE_TO_EV)
    assert result["source_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert result["source_bytes"] == len(body.encode())
    assert result["source_complete"] is True
    assert result["final_coordinates_angstrom"] == [[0, 0, 0], [0, 0, 1], [1, 0, 0]]
    assert result["scientific_acceptance"] == "PENDING"
    assert result["elapsed_time_s"] == pytest.approx(62.3)


@pytest.mark.parametrize("version", ["5.0.4", "6.0.1", "6.1.0"])
def test_supported_version_grammars(tmp_path: Path, version: str) -> None:
    result = parsed(tmp_path, HEADER.replace("6.1.0", version) + ENERGY + END)
    assert result["parser_accepted"] is True


def test_unqualified_major_version_is_rejected(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER.replace("6.1.0", "7.0.0") + ENERGY + END)
    assert result["parser_accepted"] is False
    assert "ENGINE_VERSION_OUTSIDE_ADAPTER_SCOPE" in result["parser_acceptance_reasons"]


@pytest.mark.parametrize("tail", ["* O   R   C   A *\n", "Program Version 6.0.1\n", "INPUT FILE\n| 1> ! PBE SP\n"])
def test_final_empty_invocation_resets_every_observation(tmp_path: Path, tail: str) -> None:
    result = parsed(tmp_path, HEADER + GEOMETRY + ENERGY + END + tail)
    assert result["parser_accepted"] is False
    assert result["normal_termination"] is False
    assert result["energy_hartree"] is None
    assert result["scf_iterations"] is None
    assert result["frequency_cm1"] is None
    assert result["final_coordinates_angstrom"] is None
    assert result["job_count"] == 2


def test_second_invocation_excludes_old_failure(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + "ORCA finished by error termination in SCF\n" + HEADER + ENERGY + END)
    assert result["parser_accepted"] is True
    assert result["job_index"] == 2
    assert result["fatal_marker"] is None


def test_initial_banner_and_version_are_one_job(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + ENERGY + END)
    assert result["job_count"] == 1


def test_initial_preamble_failure_survives_version(tmp_path: Path) -> None:
    body = HEADER.replace("Program Version", "ERROR: startup failure\nProgram Version") + ENERGY + END
    assert parsed(tmp_path, body)["parser_accepted"] is False


@pytest.mark.parametrize(
    "failure",
    [
        "SCF NOT CONVERGED AFTER 1 CYCLES",
        "SCF did not converge",
        "ORCA finished by error termination in SCF",
        "ERROR: bad input",
    ],
)
def test_failure_is_not_cleared_by_a_normal_footer(tmp_path: Path, failure: str) -> None:
    result = parsed(tmp_path, HEADER + ENERGY + failure + "\n" + END)
    assert result["parser_accepted"] is False
    assert result["normal_termination"] is True  # Observation remains distinct from acceptance.


def test_input_echo_cannot_supply_success_version_or_results(tmp_path: Path) -> None:
    fake = (
        "INPUT FILE\n"
        + "".join(
            f"| {index}> # {line}\n"
            for index, line in enumerate((ENERGY + END + "Program Version 9.0.0\n").splitlines(), 1)
        )
        + "****END OF INPUT****\n"
    )
    result = parsed(tmp_path, HEADER + fake)
    assert result["parser_accepted"] is False
    assert result["energy_hartree"] is None
    assert result["engine_version"] == "6.1.0"
    assert result["normal_termination"] is False


@pytest.mark.parametrize("version", ["5.0.3", "6.0.1-f.3", "6.1.1"])
def test_numbered_echo_footer_opens_the_output_section(tmp_path: Path, version: str) -> None:
    body = (
        HEADER.replace("6.1.0", version)
        + "INPUT FILE\n|  1> ! HF def2-SVP SP\n|  2> # ORCA TERMINATED NORMALLY\n"
        + "| 15>                          ****END OF INPUT****\n"
        + GEOMETRY
        + ENERGY
        + END
    )
    result = parsed(tmp_path, body)
    assert result["engine_version"] == version
    assert result["parser_accepted"] is True
    assert result["energy_hartree"] == -76.125
    assert result["atom_count"] == 3
    assert result["source_sha256"] == hashlib.sha256(body.encode()).hexdigest()


@pytest.mark.parametrize("payload", ["# ****END OF INPUT****", "****END OF INPUT**** trailing", "END OF INPUT"])
def test_numbered_echo_text_cannot_close_the_echo(tmp_path: Path, payload: str) -> None:
    result = parsed(tmp_path, HEADER + f"INPUT FILE\n| 3> {payload}\n" + ENERGY + END)
    assert result["parser_accepted"] is False
    assert result["normal_termination"] is False
    assert result["energy_hartree"] is None


def test_numbered_footer_does_not_clear_unsupported_methods_or_open_blocks(tmp_path: Path) -> None:
    result = parsed(
        tmp_path,
        HEADER + "INPUT FILE\n| 1> ! HF STO-3G SP\n| 2> %scf MaxIter 20\n| 3> ****END OF INPUT****\n" + ENERGY + END,
    )
    assert result["parser_accepted"] is False
    assert result["energy_hartree"] == -76.125
    assert "INPUT_BLOCK_UNCLOSED" in result["parser_acceptance_reasons"]
    assert "INPUT_KEYWORD_OUTSIDE_SCOPE:sto-3g" in result["parser_acceptance_reasons"]


def test_non_numbered_input_echo_is_not_output_evidence(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + "INPUT FILE\n" + ENERGY + END + "****END OF INPUT****\n")
    assert result["parser_accepted"] is False
    assert result["electronic_converged"] is False


@pytest.mark.parametrize("route", ["PBE OptTS", "PBE IRC", "PBE NEB-TS", "PBE GOAT", "PBE MD"])
def test_unsupported_tasks_cannot_be_called_sp(tmp_path: Path, route: str) -> None:
    result = parsed(tmp_path, HEADER + echo(route) + ENERGY + END, task="sp")
    assert result["parser_accepted"] is False
    assert "TASK_OUTSIDE_ADAPTER_SCOPE" in result["parser_acceptance_reasons"]


@pytest.mark.parametrize("line", ["| 1> $new_job", "| 1> %compound", "$new_job", "JOB NUMBER 2"])
def test_multijob_is_outside_scope(tmp_path: Path, line: str) -> None:
    result = parsed(tmp_path, HEADER + line + "\n" + ENERGY + END)
    assert result["parser_accepted"] is False
    assert "UNSUPPORTED_COMPOUND_OR_NEW_JOB" in result["parser_acceptance_reasons"]


@pytest.mark.parametrize("requested", ["auto", "opt", "sp"])
def test_normal_footer_does_not_certify_failed_optimization(tmp_path: Path, requested: str) -> None:
    result = parsed(
        tmp_path,
        HEADER
        + echo("PBE Opt")
        + GEOMETRY
        + ENERGY
        + "The optimization did not converge but reached the maximum number of\noptimization cycles. Please check your results very carefully.\n"
        + END,
        task=requested,
    )
    assert result["normal_termination"] is True
    assert result["geometry_converged"] is False
    assert result["parser_accepted"] is False


def test_optfreq_phase_preserves_optimization_marker(tmp_path: Path) -> None:
    body = (
        HEADER
        + echo("PBE Opt Freq")
        + GEOMETRY
        + ENERGY
        + "THE OPTIMIZATION HAS CONVERGED\n"
        + ENERGY
        + frequency()
        + END
    )
    result = parsed(tmp_path, body, task="OptFreq")
    assert result["parser_accepted"] is True
    assert result["geometry_converged"] is True
    assert result["scf_iterations"] == 20
    assert result["frequency_complete"] is True
    assert len(result["frequency_cm1"]) == 9


def test_explicit_opt_contract_cannot_be_satisfied_by_sp(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + echo("PBE SP") + ENERGY + END, task="opt")
    assert result["parser_accepted"] is False
    assert "EXPECTED_TASK_MISMATCH" in result["parser_acceptance_reasons"]
    assert "GEOMETRY_CONVERGENCE_MISSING" in result["parser_acceptance_reasons"]


@pytest.mark.parametrize("suffix", ["", " -76.124 junk", " -76_124", " 1e308"])
def test_unusable_final_energy_cannot_reuse_an_earlier_value(tmp_path: Path, suffix: str) -> None:
    result = parsed(tmp_path, HEADER + ENERGY + "FINAL SINGLE POINT ENERGY" + suffix + "\n" + END)
    assert result["parser_accepted"] is False
    assert result["energy_hartree"] is None
    assert result["energy"]["value"] is None


def test_spin_is_bound_to_the_final_scf(tmp_path: Path) -> None:
    spin = "Expectation value of <S**2> : 0.75\nIdeal value S*(S+1) for S=0.5 : 0.75\n"
    result = parsed(tmp_path, HEADER + ENERGY + spin + ENERGY + END)
    assert result["parser_accepted"] is True
    assert result["spin_squared"] is None
    assert result["ideal_spin_squared"] is None


def test_final_scf_cannot_borrow_an_older_energy(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + ENERGY + "* SCF CONVERGED AFTER 2 CYCLES *\n" + END)
    assert result["parser_accepted"] is False
    assert result["energy_hartree"] is None


@pytest.mark.parametrize("header", ["SCF ITERATIONS", "----------------S-C-F----------------"])
def test_truncated_new_scf_phase_cannot_inherit_success(tmp_path: Path, header: str) -> None:
    result = parsed(tmp_path, HEADER + ENERGY + END + header + "\nITER 0\n")
    assert result["parser_accepted"] is False
    assert result["electronic_converged"] is False
    assert result["normal_termination"] is False
    assert result["energy_hartree"] is None


@pytest.mark.parametrize("decoration", ["", "*", "***", "***************"])
def test_decorated_scf_marker_is_recognized(tmp_path: Path, decoration: str) -> None:
    body = (
        HEADER
        + ENERGY.replace(
            "* SCF CONVERGED AFTER 10 CYCLES *", f"{decoration} SCF CONVERGED AFTER 10 CYCLES {decoration}"
        )
        + END
    )
    assert parsed(tmp_path, body)["parser_accepted"] is True


def test_full_frequency_table_and_imaginary_policy(tmp_path: Path) -> None:
    body = (
        HEADER
        + echo("PBE Freq")
        + GEOMETRY
        + ENERGY
        + frequency((-2, 0, 0, 0, 0, 0, -100, 3600, 3700))
        + "THERMOCHEMISTRY\n0: 123 cm**-1\n"
        + END
    )
    result = parsed(tmp_path, body)
    assert result["parser_accepted"] is True
    assert result["negative_frequencies_cm1"] == [-2, -100]
    assert result["imaginary_frequencies_cm1"] == [-100]
    assert len(result["frequency_cm1"]) == 9
    assert result["scientific_acceptance"] == "PENDING"


@pytest.mark.parametrize(
    "change", ["truncated", "duplicate", "nonfinite", "missing_count", "second_block", "malformed"]
)
def test_incomplete_frequency_observation_cannot_pass(tmp_path: Path, change: str) -> None:
    body = HEADER + GEOMETRY + ENERGY + frequency() + END
    if change == "truncated":
        body = body.replace("8: 3700 cm**-1\n", "")
    elif change == "duplicate":
        body = body.replace("8: 3700", "7: 3700")
    elif change == "nonfinite":
        body = body.replace("8: 3700", "8: NaN")
    elif change == "missing_count":
        body = HEADER + ENERGY + frequency() + END
    elif change == "second_block":
        body = body.replace(END, frequency((0,)) + END)
    else:
        body = body.replace("8: 3700 cm**-1", "8: nonsense")
    result = parsed(tmp_path, body, task="freq")
    assert result["parser_accepted"] is False
    assert result["frequency_complete"] is False
    assert result["frequency_cm1"] is None


def test_spin_squared_and_ideal_are_observations(tmp_path: Path) -> None:
    result = parsed(
        tmp_path,
        HEADER + ENERGY + "Expectation value of <S**2> : 2.005700\nIdeal value S*(S+1) for S=1.0 : 2.000000\n" + END,
    )
    assert result["parser_accepted"] is True
    assert result["spin_squared"] == 2.0057
    assert result["ideal_spin_squared"] == 2.0


def test_cpcm_and_smd_are_observed_outside_input_echo(tmp_path: Path) -> None:
    cpcm = "CPCM SOLVATION MODEL\nCPCM parameters:\n  Epsilon ... 80.4\n  Epsilon function type ... CPCM\nSolvent: ... WATER\n"
    result = parsed(tmp_path, HEADER + echo("PBE CPCM(WATER)") + cpcm + ENERGY + END)
    assert result["parser_accepted"] is True
    assert result["solvation"] == {"cpcm_observed": True, "solvent": "WATER", "epsilon": 80.4, "smd_observed": False}
    result = parsed(tmp_path, HEADER + cpcm + "SMD-CDS solvent descriptors:\n" + ENERGY + END)
    assert result["solvation"]["smd_observed"] is True
    result = parsed(tmp_path, HEADER + "INPUT FILE\n" + cpcm + "****END OF INPUT****\n" + ENERGY + END)
    assert result["solvation"]["cpcm_observed"] is False
    assert result["solvation"]["epsilon"] is None


def test_cpcm_is_final_job_bound_and_rejects_invalid_dielectric(tmp_path: Path) -> None:
    cpcm = "CPCM SOLVATION MODEL\nEpsilon ... 80.4\nSolvent: ... WATER\n"
    result = parsed(tmp_path, HEADER + cpcm + ENERGY + END + HEADER + ENERGY + END)
    assert result["solvation"]["cpcm_observed"] is False
    result = parsed(tmp_path, HEADER + cpcm.replace("80.4", "-1") + ENERGY + END)
    assert result["parser_accepted"] is False
    assert "INVALID_SOLVENT_DIELECTRIC" in result["parser_acceptance_reasons"]


@pytest.mark.parametrize("value", ["nan", "Inf", "1e999", "1e-999", "garbage"])
def test_invalid_or_unrepresentable_energy_is_rejected(tmp_path: Path, value: str) -> None:
    result = parsed(tmp_path, HEADER + ENERGY.replace("-76.125", value) + END)
    assert result["parser_accepted"] is False
    assert result["energy_hartree"] is None
    json.dumps(result, allow_nan=False)


def test_d_exponent_is_supported(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + ENERGY.replace("-76.125", "-7.6125D+01") + END)
    assert result["parser_accepted"] is True
    assert result["energy_hartree"] == -76.125


@pytest.mark.parametrize("change", ["atom_count", "symbol", "missing_row", "nan", "second_unclosed"])
def test_malformed_coordinate_block_is_rejected(tmp_path: Path, change: str) -> None:
    body = HEADER + GEOMETRY + ENERGY + END
    if change == "atom_count":
        body = body.replace("Number of atoms 3", "Number of atoms 2")
    elif change == "symbol":
        body = body.replace("O 0.0", "Xx 0.0")
    elif change == "missing_row":
        body = body.replace("H 1.0 0.0 0.0\n", "")
    elif change == "nan":
        body = body.replace("O 0.0", "O nan")
    else:
        body += "CARTESIAN COORDINATES (ANGSTROEM)\nO 0 0 0\n"
    assert parsed(tmp_path, body)["parser_accepted"] is False


def test_atom_count_can_be_observed_from_a_complete_geometry_block(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + GEOMETRY.replace("Number of atoms 3\n", "") + ENERGY + frequency() + END)
    assert result["atom_count"] == 3
    assert result["parser_accepted"] is True


@pytest.mark.parametrize("tail", [True, False])
def test_engrad_complete_dimensions_units_and_force_sign(tmp_path: Path, tail: bool) -> None:
    path = engrad(tmp_path, tail=tail)
    result = wrapper.parse_engrad(path)
    assert result["parser_accepted"] is True
    assert result["gradients"]["values"][0] == [0.001, 0.002, 0.003]
    assert len(result["forces"]["values"]) == 9
    assert result["forces"]["values"][0] == pytest.approx(-0.001 * orca.HARTREE_TO_EV / orca.BOHR_TO_ANGSTROM)
    assert (result["atomic_numbers"] is not None) == tail


def test_engrad_pair_binds_energy_atom_order_and_coordinates(tmp_path: Path) -> None:
    result = parsed(
        tmp_path, HEADER + echo("PBE EnGrad") + GEOMETRY + ENERGY + END, task="EnGrad", engrad_path=engrad(tmp_path)
    )
    assert result["parser_accepted"] is True
    assert result["gradients"]["values"] is not None


@pytest.mark.parametrize(
    "change", ["energy", "count", "order", "coordinates", "partial", "nonfinite", "gradient_shape"]
)
def test_invalid_or_mismatched_engrad_is_not_attached(tmp_path: Path, change: str) -> None:
    path = engrad(tmp_path)
    text = path.read_text(encoding="utf-8")
    if change == "energy":
        text = text.replace("-76.125", "-76.0")
    elif change == "count":
        text = text.replace("\n3\n", "\n2\n")
    elif change == "order":
        text = text.replace("8 0 0 0", "1 0 0 0")
    elif change == "coordinates":
        text = text.replace("8 0 0 0", "8 0 0 1")
    elif change == "partial":
        text = text.replace("0.002\n", "", 1)
    elif change == "nonfinite":
        text = text.replace("0.002\n", "nan\n", 1)
    else:
        text = text.replace("0.001\n", "0.001 0.002\n", 1)
    path.write_bytes(text.encode("utf-8"))
    result = parsed(tmp_path, HEADER + GEOMETRY + ENERGY + END, task="engrad", engrad_path=path)
    assert result["parser_accepted"] is False
    assert result["gradients"]["values"] is None


def test_engrad_weak_binding_is_explicit(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + GEOMETRY + ENERGY + END, task="engrad", engrad_path=engrad(tmp_path, tail=False))
    assert result["parser_accepted"] is True
    assert any("atom-order/geometry binding unavailable" in item for item in result["warnings"])


def test_engrad_task_requires_artifact(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + ENERGY + END, task="engrad")
    assert result["parser_accepted"] is False
    assert "ENGRAD_ARTIFACT_REQUIRED" in result["parser_acceptance_reasons"]


def test_missing_source_empty_invalid_encoding_and_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "source.out"
    assert orca.parse(path)["source_complete"] is False
    path.write_bytes(b"")
    assert orca.parse(path)["parser_accepted"] is False
    path.write_bytes((HEADER + ENERGY + END).encode("utf-8") + b"\xff")
    assert orca.parse(path)["source_complete"] is False
    path.write_bytes((HEADER + ENERGY + END).encode("utf-8"))
    monkeypatch.setattr(orca, "MAX_LINE_BYTES", 10)
    assert orca.parse(path)["source_complete"] is False


def test_file_size_and_job_count_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "source.out"
    path.write_bytes((HEADER + ENERGY + END).encode("utf-8"))
    monkeypatch.setattr(orca, "MAX_ARTIFACT_BYTES", 100)
    assert orca.parse(path)["source_complete"] is False
    monkeypatch.setattr(orca, "MAX_ARTIFACT_BYTES", 1024 * 1024)
    monkeypatch.setattr(orca, "MAX_JOBS", 1)
    path.write_bytes(((HEADER + ENERGY + END) * 2).encode("utf-8"))
    result = orca.parse(path)
    assert result["parser_accepted"] is False
    assert result["source_complete"] is True


def test_source_change_during_read_cannot_certify_hash(tmp_path: Path) -> None:
    path = tmp_path / "source.out"
    path.write_bytes((HEADER + ENERGY + END).encode("utf-8"))
    source = orca._source()
    stream = orca._lines(path, source)
    next(stream)
    with path.open("ab") as handle:
        handle.write(b"source changed\n")
    list(stream)
    assert source["source_complete"] is False
    assert "SOURCE_CHANGED_DURING_READ" in source["errors"]


def test_invalid_task_contract(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="task must"):
        orca.parse(tmp_path / "not_read.out", task="NEB")


def test_cli_exit_codes_and_isolated_runtime(tmp_path: Path) -> None:
    installed = tmp_path / "installed/scripts"
    shared = installed / "_shared"
    shared.mkdir(parents=True)
    shutil.copy2(CLI, installed / "parse_orca.py")
    shutil.copy2(CORE_PATH, shared / "orca_output.py")
    path = tmp_path / "synthetic.out"
    path.write_bytes((HEADER + ENERGY + END).encode("utf-8"))
    command = [sys.executable, str(installed / "parse_orca.py"), str(path), "--json", "--task", "sp"]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["parser_accepted"] is True
    path.write_bytes(HEADER.encode("utf-8"))
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert completed.returncode == 2
    assert json.loads(completed.stdout)["parser_accepted"] is False


def test_checked_in_synthetic_fixtures(tmp_path: Path) -> None:
    assert wrapper.parse(FIXTURES / "sp.txt", task="sp")["parser_accepted"] is True
    assert wrapper.parse(FIXTURES / "optfreq.txt", task="optfreq")["parser_accepted"] is True
    assert wrapper.parse_engrad(FIXTURES / "water.engrad")["parser_accepted"] is True


def test_crlf_raw_identity_is_preserved_for_output_and_input(tmp_path: Path) -> None:
    """Platform text translation must never change the source-evidence digest."""
    output = tmp_path / "crlf.out"
    output_lf = (HEADER + ENERGY + END).encode("utf-8")
    output_raw = output_lf.replace(b"\n", b"\r\n")
    output.write_bytes(output_raw)
    parsed_output = orca.parse(output)
    assert parsed_output["parser_accepted"] is True
    assert parsed_output["source_complete"] is True
    assert parsed_output["source_sha256"] == hashlib.sha256(output_raw).hexdigest()
    assert parsed_output["source_sha256"] != hashlib.sha256(output_lf).hexdigest()
    assert parsed_output["source_bytes"] == len(output_raw)
    assert output.read_bytes() == output_raw

    preflight = load(ROOT / "skills/tsao-dft-researcher/scripts/preflight_orca_input.py")
    source = tmp_path / "crlf.inp"
    input_text = (
        "# SYNTHETIC SOFTWARE TEST — NOT SCIENTIFIC DATA\n"
        "! HF def2-SVP SP\n%maxcore 256\n* xyz 0 1\n"
        "O 0 0 0\nH .75 0 .6\nH -.75 0 .6\n*\n"
    )
    input_lf = input_text.encode("utf-8")
    input_raw = input_lf.replace(b"\n", b"\r\n")
    source.write_bytes(input_raw)
    parsed_input = preflight.preflight(source)
    assert parsed_input["ok"] is True
    assert parsed_input["source"]["complete"] is True
    assert parsed_input["source"]["sha256"] == hashlib.sha256(input_raw).hexdigest()
    assert parsed_input["source"]["sha256"] != hashlib.sha256(input_lf).hexdigest()
    assert parsed_input["source"]["size_bytes"] == len(input_raw)
    assert source.read_bytes() == input_raw


@pytest.mark.parametrize("tail", ["OptTS", "TDDFT", "NEB-TS", "MORead"])
def test_paired_input_comment_cannot_hide_task_or_wavefunction_controls(tmp_path: Path, tail: str) -> None:
    result = parsed(tmp_path, HEADER + echo(f"HF def2-SVP SP # comment # {tail}") + ENERGY + END)
    assert result["parser_accepted"] is False
    assert any("INPUT_KEYWORD_OUTSIDE_SCOPE" in item for item in result["parser_acceptance_reasons"])


def test_paired_comment_records_active_pal_tail(tmp_path: Path) -> None:
    job = orca._fresh(Path("synthetic.out"), 1, 0)
    orca._echo_input_line(job, "! HF def2-SVP SP # comment # PAL32")
    assert "pal32" in job["_keywords"]
    assert not job["_errors"]


@pytest.mark.parametrize(
    "block",
    [
        "%tddft nroots 3 end",
        "%basis NewGTO H end end",
        "%moinp external.gbw",
        "%md timestep 1 end",
        "%cpcm smd true end",
    ],
)
def test_unsupported_echo_block_cannot_be_certified_from_ground_state_sp(tmp_path: Path, block: str) -> None:
    inputs = f"INPUT FILE\n| 1> ! HF def2-SVP SP\n| 2> {block}\n****END OF INPUT****\n"
    result = parsed(tmp_path, HEADER + inputs + ENERGY + END)
    assert result["parser_accepted"] is False
    assert any("INPUT_BLOCK_OUTSIDE_SCOPE" in item for item in result["parser_acceptance_reasons"])


@pytest.mark.parametrize("block", ["%pal nprocs 2 end", "%pal\n nprocs 2\nend", "%scf MaxIter 50 end", "%maxcore 256"])
def test_supported_echo_resource_blocks_remain_parseable(tmp_path: Path, block: str) -> None:
    inputs = (
        "INPUT FILE\n| 1> ! HF def2-SVP SP\n"
        + "".join(f"| {index}> {line}\n" for index, line in enumerate(block.splitlines(), 2))
        + "****END OF INPUT****\n"
    )
    result = parsed(tmp_path, HEADER + inputs + ENERGY + END)
    assert result["parser_accepted"] is True, result["parser_acceptance_reasons"]


@pytest.mark.parametrize(
    "block",
    [
        "%scf BrokenOption 5 end",
        "%pal nprocs 0 end",
        "%scf MaxIter NaN end",
        "%scf MaxIter 5",
        "%maxcore 0",
        "%geom Constraints { B 0 1 C } end end",
    ],
)
def test_unsupported_echo_block_options_are_rejected(tmp_path: Path, block: str) -> None:
    inputs = f"INPUT FILE\n| 1> ! HF def2-SVP SP\n| 2> {block}\n****END OF INPUT****\n"
    assert parsed(tmp_path, HEADER + inputs + ENERGY + END)["parser_accepted"] is False


def test_raw_optfreq_is_never_downgraded_to_sp(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + echo("HF def2-SVP OptFreq") + ENERGY + END)
    assert result["task"] == "optfreq"
    assert result["parser_accepted"] is False
    assert "GEOMETRY_CONVERGENCE_MISSING" in result["parser_acceptance_reasons"]
    assert "COMPLETE_FREQUENCIES_MISSING" in result["parser_acceptance_reasons"]


def test_input_and_output_echo_use_the_same_orca_comment_rules() -> None:
    preflight = load(ROOT / "skills/tsao-dft-researcher/scripts/preflight_orca_input.py")
    for line in (
        "! HF # comment # SP",
        "! HF SP # comment # OptTS",
        '*xyzfile 0 1 "a#b.xyz" # comment',
        "#one# ! HF #two# SP",
    ):
        assert orca._commentless(line) == preflight._commentless(line)


def test_scf_failure_fact_survives_generic_error_footer(tmp_path: Path) -> None:
    body = (
        HEADER
        + GEOMETRY
        + "SCF ITERATIONS\nSCF NOT CONVERGED AFTER 1 CYCLES\nORCA finished by error termination in SCF\n"
    )
    result = parsed(tmp_path, body)
    assert result["parser_accepted"] is False
    assert result["scf_failure_observed"] is True
    assert "SCF_NOT_CONVERGED" in result["parser_acceptance_reasons"]
    assert set(result["fatal_markers"]) == {"SCF_NOT_CONVERGED", "ENGINE_ERROR"}
    assert result["fatal_marker"] == "ENGINE_ERROR"


@pytest.mark.parametrize(
    "failure",
    ["MPI_ABORT was invoked", "License check failed", "out of memory", "error while loading shared libraries"],
)
def test_explicit_infrastructure_failure_cannot_be_hidden_by_scf_failure(tmp_path: Path, failure: str) -> None:
    result = parsed(tmp_path, HEADER + "SCF NOT CONVERGED\n" + failure + "\n" + END)
    assert result["scf_failure_observed"] is True
    assert result["infrastructure_failures"]
    assert result["parser_accepted"] is False


def test_stage_failure_observations_are_final_job_bound(tmp_path: Path) -> None:
    result = parsed(
        tmp_path, HEADER + "SCF NOT CONVERGED\nThe optimization did not converge\nMPI_ABORT\n" + HEADER + ENERGY + END
    )
    assert result["parser_accepted"] is True
    assert result["scf_failure_observed"] is False
    assert result["geometry_failure_observed"] is False
    assert result["infrastructure_failures"] == []


def test_mpi_process_count_is_observed_outside_echo(tmp_path: Path) -> None:
    marker = "* Program running with 2 parallel MPI-processes *\n"
    result = parsed(tmp_path, HEADER + marker + ENERGY + END)
    assert result["observed_mpi_processes"] == 2
    assert result["parser_accepted"] is True
    result = parsed(tmp_path, HEADER + "INPUT FILE\n| 1> # " + marker + "****END OF INPUT****\n" + ENERGY + END)
    assert result["observed_mpi_processes"] is None
    result = parsed(tmp_path, HEADER + marker + ENERGY + END + HEADER + ENERGY + END)
    assert result["observed_mpi_processes"] is None


def test_mpi_planned_count_is_not_a_runtime_observation(tmp_path: Path) -> None:
    result = parsed(tmp_path, HEADER + "Number of parallel processes will be: 2\n" + ENERGY + END)
    assert result["observed_mpi_processes"] is None


def test_conflicting_mpi_process_counts_are_rejected(tmp_path: Path) -> None:
    result = parsed(
        tmp_path,
        HEADER
        + "Program running with 2 parallel MPI-processes\nProgram running with 4 parallel MPI-processes\n"
        + ENERGY
        + END,
    )
    assert result["parser_accepted"] is False
    assert "INCONSISTENT_MPI_PROCESS_COUNT" in result["parser_acceptance_reasons"]


@pytest.mark.parametrize("alias", ["PAL1", "PAL9", "PAL128", "PAL02"])
def test_unknown_pal_alias_in_echo_is_rejected(tmp_path: Path, alias: str) -> None:
    result = parsed(tmp_path, HEADER + echo(f"HF def2-SVP SP {alias}") + ENERGY + END)
    assert result["parser_accepted"] is False
