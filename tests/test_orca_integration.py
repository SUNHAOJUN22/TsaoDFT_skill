"""ORCA software integration contracts; synthetic data, no engine execution."""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
HPC = ROOT / "skills/tsao-dft-hpc-provenance"


def load(name: str) -> ModuleType:
    path = HPC / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_orca_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


manifest_api = load("validate_hpc_manifest")
scripts = load("generate_job_script")
capability = load("engine_capability")
parsers = load("engine_parser_contract")


@pytest.fixture
def manifest() -> dict[str, Any]:
    value = yaml.safe_load((HPC / "templates/hpc-manifest.yaml").read_text())
    value.update(
        engine="orca",
        engine_version="6.1.0",
        executable="/opt/orca/orca",
        input="job.inp",
        stdout="job.out",
        stderr="job.err",
        workdir=".",
        scheduler="local",
        launcher="",
        orca={"nprocs": 2, "maxcore_mb_per_process": 512},
        expected_outputs=["job.out", "job.engrad"],
    )
    value["resources"].update(nodes=1, tasks_per_node=2, cpus_per_task=1, memory_gb=2)
    value["environment"]["variables"] = {"OMP_NUM_THREADS": "1"}
    value["preflight"] = {"argv": ["python", "preflight_orca_input.py", "job.inp", "--json"], "run_in_job": True}
    value["parser"] = {"argv": ["python", "parse_orca.py", "job.out", "--json"], "run_in_job": True}
    return value


@pytest.mark.parametrize(
    "executable", ["/opt/orca/orca", "/opt/ORCA Install/orca", r"C:\Program Files\ORCA\orca.exe", "C:/ORCA/orca.exe"]
)
def test_absolute_driver_paths_are_quoted_without_mpi_launcher(manifest, executable) -> None:
    manifest["executable"] = executable
    assert manifest_api.validate(manifest)[0] == []
    assert scripts.execution_argv(manifest) == [executable, "job.inp"]
    for shell in ("posix", "powershell"):
        script = scripts.build(manifest, shell=shell)
        assert "approval is pending" in script
        assert "mpirun" not in script
        assert "exit 64" in script


@pytest.mark.parametrize(
    "executable", [None, [], "orca", "./orca", "C:orca.exe", "/bin/python", "/opt/../orca", "/opt/orca\n/orca"]
)
def test_unresolved_or_non_orca_paths_are_rejected(manifest, executable) -> None:
    manifest["executable"] = executable
    assert any("ORCA executable" in e for e in manifest_api.validate(manifest)[0])


@pytest.mark.parametrize(
    "launcher", ["auto", {"argv": ["mpirun", "-np", "2"]}, {"argv": ["mpiexec", "-n", "2"]}, {"argv": ["srun"]}]
)
def test_external_driver_launchers_are_rejected_even_in_direct_script_api(manifest, launcher) -> None:
    manifest.update(scheduler="slurm", launcher=launcher)
    assert any("ORCA driver" in e for e in manifest_api.validate(manifest)[0])
    with pytest.raises(ValueError, match="ORCA starts its own MPI"):
        scripts.execution_argv(manifest)


@pytest.mark.parametrize(
    "section,key,value,fragment",
    [
        ("resources", "nodes", 2, "one node"),
        ("resources", "gpus_per_node", 1, "CPU-only"),
        ("resources", "cpus_per_task", 2, "one CPU"),
        ("resources", "tasks_per_node", 1, "allocate nprocs"),
        ("resources", "memory_gb", 1, "75%"),
        ("resources", "memory_gb", float("nan"), "positive numeric"),
        ("resources", "memory_gb", float("inf"), "positive numeric"),
        ("orca", "nprocs", True, "must be an integer"),
        ("orca", "maxcore_mb_per_process", 0, "must be >=1"),
    ],
)
def test_orca_resources_are_explicit_and_finite(manifest, section, key, value, fragment) -> None:
    manifest[section][key] = value
    assert any(fragment in e for e in manifest_api.validate(manifest)[0])


def test_orca_resource_block_is_required(manifest) -> None:
    del manifest["orca"]
    assert any("requires orca.nprocs" in e for e in manifest_api.validate(manifest)[0])


def test_capability_hold_accepts_windows_executable_but_not_gpu() -> None:
    document = yaml.safe_load((HPC / "templates/orca-engine-capability.yaml").read_text())
    document["executable_name"] = "orca.exe"
    document["evidence"]["version_probe_argv"][0] = "orca.exe"
    report = capability.validate_document(document)
    assert report["ok"] is True
    assert report["state"] == "EXTERNAL_HOLD"
    document["accelerator"].update(backend="cuda", enabled=True, gpu_vendor="nvidia")
    assert "CPU backend only" in " ".join(capability.validate_document(document)["errors"])


def test_orca_shared_parser_schema_and_source_binding(tmp_path: Path) -> None:
    output = tmp_path / "synthetic.out"
    output.write_text(
        "# SYNTHETIC SOFTWARE TEST / NOT SCIENTIFIC DATA\n"
        "* O   R   C   A *\nProgram Version 6.1.0\n"
        "*** SCF CONVERGED AFTER 5 CYCLES ***\n"
        "FINAL SINGLE POINT ENERGY -76.0\n****ORCA TERMINATED NORMALLY****\n"
    )
    result = parsers.parse_engine_output("orca", output)
    schema = json.loads((HPC / "templates/engine-parser-result.schema.json").read_text())
    Draft202012Validator(schema).validate(result)
    assert result["parser_accepted"] is True
    assert result["energy"]["value"] == pytest.approx(-76 * parsers.HARTREE_TO_EV)
    assert result["source_artifact"]["sha256"] == parsers.sha256_file(output)
    assert result["scientific_acceptance"] == "PENDING"
    output.write_text(output.read_text() + "* O   R   C   A *\n")
    failed = parsers.parse_engine_output("orca", output)
    assert failed["parser_accepted"] is False
    assert failed["energy"]["value"] is None


def test_orca_parser_is_usable_in_researcher_only_copy_install(tmp_path: Path) -> None:
    target = tmp_path / "skills"
    installed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/install.py"),
            "--target",
            str(target),
            "--skill",
            "tsao-dft-researcher",
            "--method",
            "copy",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr
    assert not (target / "tsao-dft-hpc-provenance").exists()
    core = target / "tsao-dft-researcher/scripts/_shared/orca_output.py"
    assert core.read_bytes() == (HPC / "scripts/orca_output.py").read_bytes()
    output = tmp_path / "synthetic.out"
    output.write_text(
        "# SYNTHETIC SOFTWARE TEST\nProgram Version 6.0.1\nSCF CONVERGED AFTER 5 CYCLES\nFINAL SINGLE POINT ENERGY -75\nORCA TERMINATED NORMALLY\n"
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(target / "tsao-dft-researcher/scripts/parse_orca.py"),
            str(output),
            "--task",
            "sp",
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert json.loads(completed.stdout)["parser_accepted"] is True


def test_orca_benchmark_schema_has_a_real_engine_identity() -> None:
    schema = json.loads((HPC / "templates/benchmark-result.schema.json").read_text())
    assert "orca" in schema["properties"]["engine"]["properties"]["name"]["enum"]
    legacy = json.loads((HPC / "templates/benchmark-result-flat-v1.0.schema.json").read_text())
    assert "orca" in legacy["properties"]["engine"]["enum"]


def test_orca_approval_has_no_implicit_override(manifest) -> None:
    changed = copy.deepcopy(manifest)
    changed["approval"] = "approved"
    assert any("requires approval_attestation" in e for e in manifest_api.validate(changed)[0])


def test_orca_inventory_never_invokes_driver_for_version(monkeypatch) -> None:
    inventory = load("inspect_execution_environment")
    monkeypatch.setattr(inventory, "resolve_command", lambda names: "/opt/orca/orca")

    def forbidden(*args, **kwargs):
        pytest.fail("ORCA inventory must not start the executable")

    result = inventory.inspect_command_group(
        {"orca": inventory.ENGINE_SPECS["orca"]}, probe_commands=True, runner=forbidden
    )
    assert result["orca"]["status"] == "AVAILABLE_NO_VERSION"
    assert result["orca"]["version"] is None


def test_orca_shared_loader_failure_is_explicit(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(parsers.importlib.util, "spec_from_file_location", lambda *args: None)
    with pytest.raises(RuntimeError, match="cannot import"):
        parsers.parse_engine_output("orca", tmp_path / "job.out")


def test_powershell_process_and_streams_use_manifest_directory(tmp_path, manifest) -> None:
    """Run a generic Python fixture to verify Windows/Pwsh process semantics."""
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        pytest.skip("PowerShell runtime is not installed on this host")
    work = tmp_path / "nested" / "run"
    work.mkdir(parents=True)
    (work / "payload.txt").write_text("EXPECTED_WORKDIR", encoding="utf-8")
    (work / "job.py").write_text(
        "from pathlib import Path\nimport sys\n"
        "print(Path('payload.txt').read_text())\n"
        "print('EXPECTED_STDERR', file=sys.stderr)\n",
        encoding="utf-8",
    )
    manifest.update(
        engine="generic", executable=sys.executable, input="job.py", workdir="nested/run", approval="not_required"
    )
    manifest["scratch"] = {"path": "scratch [literal] 'quoted'/child"}
    manifest["preflight"]["run_in_job"] = False
    manifest["parser"]["run_in_job"] = False
    script = tmp_path / "run.ps1"
    script.write_text(scripts.build(manifest, shell="powershell"), encoding="utf-8")
    completed = subprocess.run(
        [pwsh, "-NoProfile", "-File", str(script)], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (work / "job.out").read_text().strip() == "EXPECTED_WORKDIR"
    assert (work / "job.err").read_text().strip() == "EXPECTED_STDERR"
    assert not (tmp_path / "job.out").exists()
    assert (tmp_path / "scratch [literal] 'quoted'" / "child").is_dir()


def test_orca_bridge_cli_preserves_unverified_status(tmp_path, manifest) -> None:
    output = tmp_path / "job.out"
    output.write_bytes((ROOT / "skills/tsao-dft-researcher/tests/fixtures/orca/sp.txt").read_bytes())
    parser_result = parsers.parse_engine_output("orca", output)
    (tmp_path / "parser.json").write_text(json.dumps(parser_result))
    (tmp_path / "job.inp").write_text("# SYNTHETIC INPUT\n")
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "method.json").write_text(
        json.dumps(
            {
                "method_fingerprint_id": "SYNTHETIC-MF",
                "model_chemistry": {"method": "HF", "basis_or_pseudopotential": "def2-SVP"},
                "numerics": {"scf": "tight"},
            }
        )
    )
    target = tmp_path / "result.json"
    result = subprocess.run(
        [
            sys.executable,
            str(HPC / "scripts/build_benchmark_result_from_orca.py"),
            str(tmp_path / "parser.json"),
            str(tmp_path / "manifest.json"),
            str(tmp_path / "method.json"),
            "--artifact-root",
            str(tmp_path),
            "--output-artifact",
            "job.out",
            "--candidate-id",
            "synthetic",
            "--role",
            "scientific-reference",
            "--repeat-index",
            "1",
            "--out",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    record = json.loads(target.read_text())
    assert record["engine"]["name"] == "orca"
    assert record["evidence_source"]["kind"] == "imported-unverified"
    assert record["execution"]["exit_status"] != 0
