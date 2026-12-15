"""Synthetic protocol/authorization tests; this suite never launches real ORCA."""

from __future__ import annotations

import base64
import copy
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/orca_validation.py"


@pytest.fixture
def adapter(monkeypatch):
    spec = importlib.util.spec_from_file_location("orca_validation_tests", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.shutil, "which", lambda _: None)
    return module


def package(adapter, tmp_path, *, configured=False):
    executable = None
    if configured:
        executable = tmp_path / "orca"
        executable.write_text("SYNTHETIC NON-EXECUTED TEST EXECUTABLE IDENTITY\n", encoding="utf-8")
        executable.chmod(0o755)
    result = adapter.prepare(
        tmp_path / "campaign",
        orca_executable=str(executable) if executable else None,
        engine_version="6.1.0" if configured else None,
        mpi_identity="SYNTHETIC-MPI-IDENTITY" if configured else None,
    )
    return Path(result["campaign"]), result


def sign(adapter, campaign_path, case_ids=None):
    """Temporary test keys prove software checks, not independent real approval."""
    root = campaign_path.parent
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    (root / "synthetic-review-key.pem").write_bytes(public)
    cases = adapter.protocol()["cases"]
    for case in cases:
        if case_ids is not None and case["id"] not in case_ids:
            continue
        path = root / "cases" / case["id"] / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest.update(approval="approved", approval_public_key="synthetic-review-key.pem")
        now = datetime.now(UTC)
        attestation = {
            "schema_version": "1.0",
            "attestation_id": "SYNTHETIC-ORCA-TEST-ONLY",
            "identity": "software-test",
            "decision": "approved",
            "scope": "execute-reviewed-manifest",
            "issued_at": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(hours=1)).isoformat(),
            "binding": {
                "manifest_sha256": adapter.shell.manifest_sha256(manifest),
                "benchmark_plan_id": None,
                "candidate_id": case["id"],
                "method_fingerprint_digest": adapter.shell.sha256_object(
                    {"method_fingerprint_id": manifest["method_fingerprint_id"]}
                ),
            },
            "signature_algorithm": "ed25519",
            "key_fingerprint": adapter.shell.public_key_fingerprint(public),
        }
        attestation["signature"] = base64.b64encode(
            private.sign(adapter.shell.canonical_json(attestation).encode())
        ).decode()
        manifest["approval_attestation"] = attestation
        path.write_bytes(adapter._json_bytes(manifest))


def no_process(*args, **kwargs):
    pytest.fail("blocked preparation/execution must not launch a process")


def install_synthetic_process(
    adapter,
    monkeypatch,
    *,
    returncode=0,
    timeout=False,
    negative_failure=True,
    mpi_marker=True,
    unexpected_parallel=False,
    negative_message=None,
):
    calls = []
    monkeypatch.setattr(adapter.platform, "processor", lambda: "SYNTHETIC-CPU")
    spec = {case["id"]: case for case in adapter.protocol()["cases"]}

    class SyntheticProcess:
        pid = 999999999  # Never passed to the operating system in these tests.

        def __init__(self, argv, *, cwd, env, stdin, stdout, stderr, shell, **kwargs):
            assert shell is False
            assert Path(argv[0]).is_absolute()
            assert argv[1:] == ["job.inp"]
            assert env["OMP_NUM_THREADS"] == "1"
            calls.append(argv)
            reservation = json.loads((cwd / "reservation.json").read_text())
            case = spec[reservation["case_id"]]
            coordinates = "\n".join(
                str(atom[0]) + " " + " ".join(str(x) for x in atom[1:]) for atom in case["atoms_angstrom"]
            )
            text = (
                "SYNTHETIC SOFTWARE TEST OUTPUT; NOT REAL ENGINE EVIDENCE\n"
                "* O   R   C   A *\nProgram Version 6.1.0 - RELEASE -\n"
                f"INPUT FILE\n| 1> ! {case['keywords']}\n****END OF INPUT****\n"
                f"Number of atoms {len(case['atoms_angstrom'])}\n"
                f"CARTESIAN COORDINATES (ANGSTROEM)\n----------------------\n{coordinates}\n\n"
                "* SCF CONVERGED AFTER 10 CYCLES *\nFINAL SINGLE POINT ENERGY -76.0\n"
            )
            if (case["nprocs"] == 2 and mpi_marker) or unexpected_parallel:
                text += "* Program running with 2 parallel MPI-processes *\n"
            if case["group"] == "frequency":
                text += "THE OPTIMIZATION HAS CONVERGED\nVIBRATIONAL FREQUENCIES\n-------------------\n"
                text += "".join(
                    f"{index}: {value} cm**-1\n" for index, value in enumerate([0] * 6 + [1500, 3500, 3700])
                )
                text += "\nNORMAL MODES\n"
                (cwd / "job.hess").write_text("SYNTHETIC NONEMPTY HESSIAN ARTIFACT; NOT A NUMERICAL HESSIAN\n")
                (cwd / "job.xyz").write_text("3\nSYNTHETIC FINAL GEOMETRY\n" + coordinates + "\n")
            if case["group"] == "solvation":
                text += "CPCM SOLVATION MODEL\nSolvent: WATER\nEpsilon: 80.4\n"
            if case["group"] == "open_shell":
                text += "Expectation value of <S**2> : 0.750000\n"
            if case["expected_failure"] and negative_failure:
                text += (
                    "SCF NOT CONVERGED AFTER 1 CYCLES\nORCA finished by error termination in SCF\n"
                    if case["id"] == "negative-scf"
                    else "The optimization did not converge but reached the maximum number of optimization cycles\n"
                )
            elif case["id"] == "negative-opt":
                text += "THE OPTIMIZATION HAS CONVERGED\n"
            if negative_message and case["expected_failure"]:
                text += negative_message + "\n"
            if not (case["id"] == "negative-scf" and negative_failure):
                text += "****ORCA TERMINATED NORMALLY****\n"
            stdout.write(text.encode())
            if case["task"] == "EnGrad":
                count = len(case["atoms_angstrom"])
                values = ["# SYNTHETIC SOFTWARE TEST", str(count), "-76.0", *(["0.0"] * (3 * count))]
                for atom in case["atoms_angstrom"]:
                    z = adapter.orca_preflight.ATOMIC_NUMBERS[atom[0].lower()]
                    values.append(str(z) + " " + " ".join(str(float(x) / adapter.BOHR_ANGSTROM) for x in atom[1:]))
                (cwd / "job.engrad").write_text("\n".join(values) + "\n")
            self.waits = 0
            self.code = 1 if case["id"] == "negative-scf" and negative_failure and returncode == 0 else returncode

        def wait(self, timeout):
            self.waits += 1
            if globals_timeout and self.waits == 1:
                raise adapter.subprocess.TimeoutExpired("SYNTHETIC", timeout)
            return self.code

        def kill(self):
            return None

    globals_timeout = timeout
    monkeypatch.setattr(adapter.subprocess, "Popen", SyntheticProcess)
    monkeypatch.setattr(adapter, "_kill_tree", lambda process: True)
    return calls


def test_prepare_all_30_inputs_without_engine_is_complete_and_honest(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(adapter.subprocess, "Popen", no_process)
    campaign_path, report = package(adapter, tmp_path)
    assert report["ok"] is True, report["errors"]
    assert report["state"] == "BLOCKED_ENV"
    assert report["execution_state"] == "NOT_RUN"
    assert report["engine_invocations"] == 0
    assert report["case_count"] == 30
    assert report["maximum_reserved_wall_s"] == 2460
    assert report["maximum_reserved_core_hours"] == pytest.approx(2640 / 3600)
    campaign, _ = adapter.validate_campaign(campaign_path)
    for case in campaign["cases"]:
        directory = campaign_path.parent / "cases" / case["id"]
        assert json.loads((directory / "preflight.json").read_text())["ok"]
        assert json.loads((directory / "manifest.json").read_text())["approval"] == "pending"
        assert "exit 64" in (directory / "job.sh").read_text()
        assert "exit 64" in (directory / "job.ps1").read_text()
    assert adapter.assess(campaign_path)["state"] == "NOT_RUN"
    blocked = adapter.run(campaign_path)
    assert blocked["state"] == "BLOCKED" and blocked["engine_invocations"] == 0


def test_prepare_never_overwrites_an_existing_package(adapter, tmp_path):
    campaign_path, _ = package(adapter, tmp_path)
    before = campaign_path.read_bytes()
    with pytest.raises(adapter.ValidationError, match="new directory"):
        adapter.prepare(campaign_path.parent)
    assert campaign_path.read_bytes() == before


def test_pending_approved_without_signature_and_not_required_all_block(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(adapter.subprocess, "Popen", no_process)
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    case_id = adapter.protocol()["cases"][0]["id"]
    path = campaign_path.parent / "cases" / case_id / "manifest.json"
    for approval in ("pending", "approved", "not_required", "rejected"):
        manifest = json.loads(path.read_text())
        manifest["approval"] = approval
        path.write_bytes(adapter._json_bytes(manifest))
        report = adapter.run(campaign_path, case_id=case_id)
        assert report["state"] == "BLOCKED"
        assert report["engine_invocations"] == 0


@pytest.mark.parametrize("change", ["input", "executable", "threshold", "remove_case", "manifest", "signature"])
def test_identity_and_review_changes_cannot_launch(adapter, tmp_path, monkeypatch, change):
    monkeypatch.setattr(adapter.subprocess, "Popen", no_process)
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    case_id = adapter.protocol()["cases"][0]["id"]
    sign(adapter, campaign_path, [case_id])
    root = campaign_path.parent
    if change == "input":
        path = root / "cases" / case_id / "job.inp"
        path.write_text(path.read_text() + "# changed bytes\n")
    elif change == "executable":
        (tmp_path / "orca").write_text("CHANGED SYNTHETIC IDENTITY")
    elif change in {"threshold", "remove_case"}:
        document = json.loads(campaign_path.read_text())
        if change == "threshold":
            document["protocol"]["thresholds"]["parallel_energy_span_hartree"] = 999
            document["protocol_sha256"] = adapter.shell.sha256_object(document["protocol"])
        else:
            document["cases"].pop()
        campaign_path.write_bytes(adapter._json_bytes(document))
    else:
        path = root / "cases" / case_id / "manifest.json"
        manifest = json.loads(path.read_text())
        if change == "manifest":
            manifest["orca_validation"]["timeout_s"] += 1
        else:
            manifest["approval_attestation"]["signature"] = "AAAA"
        path.write_bytes(adapter._json_bytes(manifest))
    report = adapter.run(campaign_path, case_id=case_id)
    assert report["state"] == "BLOCKED"
    assert report["engine_invocations"] == 0


def test_serial_pal_raw_input_hashes_differ_and_scientific_identity_matches(adapter, tmp_path):
    campaign_path, _ = package(adapter, tmp_path)
    cases = json.loads(campaign_path.read_text())["cases"]
    assert cases[0]["input_sha256"] != cases[1]["input_sha256"]
    assert cases[0]["method_fingerprint_id"] == cases[1]["method_fingerprint_id"]
    assert [case["id"] for case in cases[:6]] == [
        f"water-sp-{mode}-r{repeat}" for repeat in range(1, 4) for mode in ("serial", "pal2")
    ]


def test_authorized_synthetic_run_retains_raw_receipt_and_missing_suite_is_inconclusive(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    case_id = "water-sp-serial-r1"
    sign(adapter, campaign_path, [case_id])
    calls = install_synthetic_process(adapter, monkeypatch)
    report = adapter.run(campaign_path, case_id=case_id)
    assert report["state"] == "COMPLETED", report["errors"]
    assert len(calls) == report["engine_invocations"] == 1
    receipt = report["attempts"][0]
    assert receipt["cpu_time_s"] is None
    assert receipt["executable_sha256_before"] == receipt["executable_sha256_after"]
    assert {"job.out", "job.stderr", "job.inp"} <= set(receipt["artifacts"])
    assessment = adapter.assess(campaign_path)
    assert assessment["state"] == "INCONCLUSIVE", assessment["errors"]
    assert len(assessment["missing_cases"]) == 29
    assert assessment["case_results"][0]["state"] == "PASS"
    assert assessment["public_L3_registered"] is False
    assert assessment["scientific_acceptance"] == "PENDING"


@pytest.mark.parametrize("returncode,timeout", [(2, False), (-9, False), (0, True)])
def test_nonzero_process_and_timeout_are_never_positive_acceptance(adapter, tmp_path, monkeypatch, returncode, timeout):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    install_synthetic_process(adapter, monkeypatch, returncode=returncode, timeout=timeout)
    result = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    assert result["engine_invocations"] == 1
    assert adapter.assess(campaign_path)["state"] == "FAILED"


@pytest.mark.parametrize("change", ["raw", "old", "exitcode", "identity", "argv", "missing_artifact", "timing"])
def test_saved_results_cannot_override_raw_bytes_or_process_evidence(adapter, tmp_path, monkeypatch, change):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    install_synthetic_process(adapter, monkeypatch)
    execution = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    attempt = Path(execution["attempts"][0]["attempt"])
    receipt_path = attempt / "receipt.json"
    receipt = json.loads(receipt_path.read_text())
    if change == "raw":
        (attempt / "job.out").write_text("forged normal termination\n")
    elif change == "old":
        receipt["campaign_sha256"] = "0" * 64
    elif change == "exitcode":
        receipt["returncode"] = 5
    elif change == "identity":
        receipt["executable_sha256_after"] = "0" * 64
    elif change == "argv":
        receipt["argv"] = ["mpirun", "orca"]
    elif change == "missing_artifact":
        receipt["artifacts"].pop("job.out")
    else:
        receipt["wall_s"] = -1
    receipt_path.write_bytes(adapter._json_bytes(receipt))
    report = adapter.assess(campaign_path)
    assert report["state"] == "FAILED", report


def test_extra_saved_parser_result_is_not_trusted(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    install_synthetic_process(adapter, monkeypatch, returncode=3)
    execution = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    attempt = Path(execution["attempts"][0]["attempt"])
    (attempt / "parsed.json").write_text('{"parser_accepted":true,"energy_hartree":-76}')
    receipt_path = attempt / "receipt.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["artifacts"] = adapter._artifact_hashes(attempt)
    receipt_path.write_bytes(adapter._json_bytes(receipt))
    assert adapter.assess(campaign_path)["state"] == "FAILED"


def test_negative_control_that_converges_is_inconclusive(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["negative-scf"])
    install_synthetic_process(adapter, monkeypatch, negative_failure=False)
    adapter.run(campaign_path, case_id="negative-scf")
    report = adapter.assess(campaign_path)
    assert report["state"] == "INCONCLUSIVE", report["errors"]
    assert report["case_results"][0]["state"] == "INCONCLUSIVE"


def test_expected_negative_controls_are_detected_without_success_fiction(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["negative-scf", "negative-opt"])
    install_synthetic_process(adapter, monkeypatch)
    for case_id in ("negative-scf", "negative-opt"):
        adapter.run(campaign_path, case_id=case_id)
    report = adapter.assess(campaign_path)
    assert report["state"] == "INCONCLUSIVE", report["errors"]
    assert [case["state"] for case in report["case_results"]] == ["PASS", "PASS"]
    assert all(case["observed"]["parser_accepted"] is False for case in report["case_results"])


def test_full_synthetic_pipeline_and_recomputed_mathematical_checks(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path)
    calls = install_synthetic_process(adapter, monkeypatch)
    execution = adapter.run(campaign_path)
    assert execution["state"] == "COMPLETED", execution["errors"]
    assert len(calls) == 30
    assessment = adapter.assess(campaign_path)
    assert assessment["state"] == "PASS", (
        assessment["errors"],
        [(x["case_id"], x["errors"]) for x in assessment["case_results"]],
    )
    assert assessment["numerical_checks"]["gradient_finite_difference"]["max_abs_error"] == 0
    assert assessment["descriptive_timing"]["serial"]["n"] == 3
    assert assessment["descriptive_timing"]["qualification"] == "UNQUALIFIED"
    assert assessment["public_support_level"] == "L2_VALIDATED_ADAPTER"
    assert assessment["scientific_acceptance"] == "PENDING"
    # All reviewed timeout reservations are consumed. A retry needs a new plan,
    # even when synthetic wall times were very short.
    monkeypatch.setattr(adapter.subprocess, "Popen", no_process)
    blocked = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    assert blocked["state"] == "BLOCKED"
    assert any("budget" in error for error in blocked["errors"])


def test_finite_difference_axis_mapping_and_force_sign(adapter):
    results = {}
    gradients = [[(atom * 3 + axis + 1) / 100 for axis in range(3)] for atom in range(3)]
    results["water-gradient"] = {"state": "PASS", "observed": {"gradients": {"values": gradients}}}
    for atom in range(3):
        for axis_index, axis in enumerate("xyz"):
            for direction, sign_value in (("minus", -1), ("plus", 1)):
                results[f"water-fd-a{atom}-{axis}-{direction}"] = {
                    "state": "PASS",
                    "observed": {"energy_hartree": -76 + sign_value * 1e-3 * gradients[atom][axis_index]},
                }
    report = adapter.numerical_checks(results)["gradient_finite_difference"]
    assert report["state"] == "PASS"
    flipped = copy.deepcopy(results)
    flipped["water-gradient"]["observed"]["gradients"]["values"][0][0] *= -1
    assert adapter.numerical_checks(flipped)["gradient_finite_difference"]["state"] == "FAILED"

    results["water-fd-a0-x-plus"]["observed"]["energy_hartree"] = 1e306
    with pytest.raises(adapter.ValidationError, match="finite difference"):
        adapter.numerical_checks(results)


def test_parallel_numerical_mismatch_cannot_publish_timing(adapter):
    results = {
        f"water-sp-{group}-r{repeat}": {"state": "PASS", "observed": {"energy_hartree": -76.0}}
        for group in ("serial", "pal2")
        for repeat in range(1, 4)
    }
    results["water-sp-pal2-r3"]["observed"]["energy_hartree"] += 1e-5
    checks = adapter.numerical_checks(results)
    assert checks["parallel_consistency"]["state"] == "FAILED"
    assert adapter._descriptive_timing(results, checks) is None
    results["water-sp-pal2-r3"]["observed"]["energy_hartree"] = 1e308
    results["water-sp-serial-r1"]["observed"]["energy_hartree"] = -1e308
    with pytest.raises(adapter.ValidationError, match="energy span"):
        adapter.numerical_checks(results)


def test_json_and_path_boundaries(adapter, tmp_path):
    path = tmp_path / "bad.json"
    for text in ('{"x":1,"x":2}', '{"x":NaN}', "[]"):
        path.write_text(text)
        with pytest.raises(adapter.ValidationError):
            adapter._read_json(path)
    for relative in ("../outside", "/outside", "C:/outside", "x\x00y"):
        with pytest.raises(adapter.ValidationError):
            adapter._contained(tmp_path, relative)
    assert adapter._finite(10**400) is False
    assert adapter._finite(True) is False


def test_changed_nonzero_receipt_cannot_become_success(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    install_synthetic_process(adapter, monkeypatch, returncode=3)
    execution = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    attempt = Path(execution["attempts"][0]["attempt"])
    path = attempt / "receipt.json"
    value = json.loads(path.read_text())
    value["returncode"] = 0
    path.write_bytes(adapter._json_bytes(value))
    report = adapter.assess(campaign_path)
    assert report["state"] == "FAILED"
    assert any("receipt is unanchored, changed" in error for error in report["errors"])


def test_missing_original_run_report_cannot_certify_a_receipt(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    install_synthetic_process(adapter, monkeypatch)
    execution = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    Path(execution["report_path"]).unlink()
    report = adapter.assess(campaign_path)
    assert report["state"] == "FAILED"
    assert any("unanchored" in error for error in report["errors"])


def test_serial_case_cannot_accept_a_parallel_runtime(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    case_id = "water-sp-serial-r1"
    sign(adapter, campaign_path, [case_id])
    install_synthetic_process(adapter, monkeypatch, unexpected_parallel=True)
    adapter.run(campaign_path, case_id=case_id)
    report = adapter.assess(campaign_path)
    assert report["case_results"][0]["state"] == "FAILED"
    assert report["state"] == "FAILED"
    assert report["descriptive_timing"] is None


def test_pal2_requested_without_observed_processes_is_inconclusive(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-pal2-r1"])
    install_synthetic_process(adapter, monkeypatch, mpi_marker=False)
    adapter.run(campaign_path, case_id="water-sp-pal2-r1")
    report = adapter.assess(campaign_path)
    assert report["state"] == "INCONCLUSIVE", report["errors"]
    case = report["case_results"][0]
    assert case["state"] == "INCONCLUSIVE"
    assert case["nprocs_requested"] == 2 and case["nprocs_observed"] is None
    assert report["descriptive_timing"] is None


@pytest.mark.parametrize("message", ["ERROR: license unavailable", "ERROR: MPI initialization failed"])
def test_environment_errors_do_not_satisfy_the_scf_negative_control(adapter, tmp_path, monkeypatch, message):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["negative-scf"])
    install_synthetic_process(adapter, monkeypatch, negative_failure=False, negative_message=message)
    adapter.run(campaign_path, case_id="negative-scf")
    report = adapter.assess(campaign_path)
    assert report["state"] == "INCONCLUSIVE", report["errors"]
    assert report["case_results"][0]["state"] == "INCONCLUSIVE"


def test_frequency_requires_raw_nonempty_hessian_and_complete_matching_xyz(adapter, tmp_path):
    parsed = {"atomic_symbols": ["O", "H", "H"], "final_coordinates_angstrom": [[0, 0, 0], [0, 0, 1], [1, 0, 0]]}
    xyz = "3\nSYNTHETIC\nO 0 0 0\nH 0 0 1\nH 1 0 0\n"
    (tmp_path / "job.xyz").write_text(xyz)
    (tmp_path / "job.hess").write_text("SYNTHETIC NONEMPTY RAW HESSIAN ARTIFACT")
    artifacts = adapter._artifact_hashes(tmp_path)
    result = adapter._frequency_files(tmp_path, artifacts, parsed)
    assert result["job.xyz"]["coordinates_match_output"] is True
    assert result["job.hess"]["numerical_hessian_validation"] is False
    for malformed in (
        "2\nSYNTHETIC\nO 0 0 0\nH 0 0 1\n",
        xyz.replace("H 1 0 0", "H 2 0 0"),
        xyz.replace("H 1 0 0", "H nan 0 0"),
    ):
        (tmp_path / "job.xyz").write_text(malformed)
        with pytest.raises(adapter.ValidationError):
            adapter._frequency_files(tmp_path, adapter._artifact_hashes(tmp_path), parsed)
    (tmp_path / "job.xyz").write_text(xyz)
    (tmp_path / "job.hess").write_text("")
    with pytest.raises(adapter.ValidationError, match="empty"):
        adapter._frequency_files(tmp_path, adapter._artifact_hashes(tmp_path), parsed)
    (tmp_path / "job.hess").unlink()
    with pytest.raises(adapter.ValidationError, match="missing"):
        adapter._frequency_files(tmp_path, adapter._artifact_hashes(tmp_path), parsed)


def test_historical_signature_is_checked_at_recorded_execution_time(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    install_synthetic_process(adapter, monkeypatch)
    adapter.run(campaign_path, case_id="water-sp-serial-r1")

    class FutureDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=2)

    monkeypatch.setattr(adapter.shell, "datetime", FutureDateTime)
    report = adapter.assess(campaign_path)
    assert report["state"] == "INCONCLUSIVE", report["errors"]
    assert report["case_results"][0]["state"] == "PASS"
    # Current-time execution approval still fails after expiration.
    blocked = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    assert blocked["state"] == "BLOCKED"
    assert blocked["engine_invocations"] == 0


def test_concurrent_run_lock_blocks_without_altering_the_lock(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    lock = campaign_path.parent / "RUNNING.lock"
    lock.write_text("SYNTHETIC EXISTING OWNER LOCK")
    monkeypatch.setattr(adapter.subprocess, "Popen", no_process)
    report = adapter.run(campaign_path)
    assert report["state"] == "BLOCKED"
    assert report["engine_invocations"] == 0
    assert lock.read_text() == "SYNTHETIC EXISTING OWNER LOCK"


def test_post_execution_artifact_capture_error_preserves_invocation_count(adapter, tmp_path, monkeypatch):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    calls = install_synthetic_process(adapter, monkeypatch)

    def failure(_):
        raise OSError("SYNTHETIC artifact read failure")

    monkeypatch.setattr(adapter, "_artifact_hashes", failure)
    report = adapter.run(campaign_path, case_id="water-sp-serial-r1")
    assert report["engine_invocations"] == len(calls) == 1
    assert report["attempts"][0]["evidence_errors"]
    assert Path(report["attempts"][0]["attempt"], "receipt.json").is_file()


def test_cli_prepare_run_assess_missing_engine_exit_status(adapter, tmp_path, monkeypatch, capsys):
    out = tmp_path / "cli-campaign"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "prepare", "--out", str(out)])
    assert adapter.main() == 0
    assert json.loads(capsys.readouterr().out)["execution_state"] == "NOT_RUN"
    for command in ("run", "assess"):
        monkeypatch.setattr(sys, "argv", [str(SCRIPT), command, "--campaign", str(out / "campaign.json")])
        assert adapter.main() == 2
        assert json.loads(capsys.readouterr().out)["state"] in {"BLOCKED", "NOT_RUN"}


def test_cli_report_write_failure_after_launch_never_claims_zero_invocations(adapter, tmp_path, monkeypatch, capsys):
    campaign_path, _ = package(adapter, tmp_path, configured=True)
    sign(adapter, campaign_path, ["water-sp-serial-r1"])
    calls = install_synthetic_process(adapter, monkeypatch)

    def fail_report(*args, **kwargs):
        raise OSError("SYNTHETIC run-report disk write failure")

    monkeypatch.setattr(adapter, "_save_report", fail_report)
    monkeypatch.setattr(
        sys, "argv", [str(SCRIPT), "run", "--campaign", str(campaign_path), "--case", "water-sp-serial-r1"]
    )
    assert adapter.main() == 2
    report = json.loads(capsys.readouterr().out)
    assert len(calls) == 1  # The synthetic process constructor was actually reached.
    assert report["state"] == "FAILED"
    assert report["engine_invocations"] is None
    assert any("invocation count is unknown" in error for error in report["errors"])
    attempts = list((campaign_path.parent / "attempts").iterdir())
    assert len(attempts) == 1
    receipt = json.loads((attempts[0] / "receipt.json").read_text())
    assert receipt["engine_invoked"] is True
    assert receipt["returncode"] == 0
    assert all((attempts[0] / name).is_file() for name in ("job.inp", "job.out", "job.stderr"))
