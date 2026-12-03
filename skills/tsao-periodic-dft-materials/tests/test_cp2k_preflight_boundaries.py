from __future__ import annotations

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/preflight_cp2k.py"
RUNTIME = runpy.run_path(str(SCRIPT))
SOURCE = (ROOT / "examples/engine-adapters/cp2k/si.inp").read_text(encoding="utf-8")
CELL = "  &CELL\n   ABC 5.43 5.43 5.43\n   PERIODIC XYZ\n  &END CELL\n"


@pytest.mark.parametrize("periodic", ["XYZ", "xyz", None])
def test_documented_periodicity_default_preserves_valid_explicit_geometry(periodic):
    text = SOURCE.replace("   PERIODIC XYZ\n", "" if periodic is None else f"   PERIODIC {periodic}\n")
    errors, _ = RUNTIME["validate"](RUNTIME["parse"](text))
    assert errors == []


def test_xyz_electrostatics_cannot_replace_a_missing_cell():
    text = SOURCE.replace(CELL, "").replace(" &DFT\n", " &DFT\n  &POISSON\n   PERIODIC XYZ\n  &END POISSON\n")
    errors, _ = RUNTIME["validate"](RUNTIME["parse"](text))
    assert any("CELL" in error for error in errors)


@pytest.mark.parametrize("section", ["CELL", "SCF", "COORD"])
@pytest.mark.parametrize("comment", ["#", "!"])
def test_commented_sections_do_not_supply_required_input_evidence(section, comment):
    text = SOURCE.replace(f"&{section}\n", f"{comment} &{section}\n")
    parsed = RUNTIME["parse"](text)
    errors, _ = RUNTIME["validate"](parsed)
    assert parsed[f"has_{section.lower()}"] is False
    assert errors


@pytest.mark.parametrize("field", ["CUTOFF", "REL_CUTOFF"])
@pytest.mark.parametrize("literal", ["NaN", "inf", "-inf", "0", "-1", "1e999", "1e-999", "unresolved"])
def test_cutoffs_must_be_resolved_positive_finite_literals(field, literal):
    source = "CUTOFF 400" if field == "CUTOFF" else "REL_CUTOFF 60"
    text = SOURCE.replace(source, f"{field} {literal}")
    errors, _ = RUNTIME["validate"](RUNTIME["parse"](text))
    assert any(field.lower() in error for error in errors)


@pytest.mark.parametrize("literal", ["400", "4.0E+2", "4.0d+2", "[Ry] 400", "[eV] 400"])
def test_positive_literal_cutoffs_keep_supported_numeric_and_unit_syntax(literal):
    errors, _ = RUNTIME["validate"](RUNTIME["parse"](SOURCE.replace("CUTOFF 400", f"CUTOFF {literal}")))
    assert errors == []


def test_comment_characters_inside_quoted_paths_are_preserved():
    text = SOURCE.replace("BASIS_SET_FILE_NAME BASIS_MOLOPT", 'BASIS_SET_FILE_NAME "basis#copy!1" # note')
    parsed = RUNTIME["parse"](text)
    errors, _ = RUNTIME["validate"](parsed)
    assert errors == []
    assert parsed["basis_files"] == ['"basis#copy!1"']


@pytest.mark.parametrize("periodic", ["INVALID", "XYZ extra"])
def test_unknown_periodicity_is_an_error(periodic):
    errors, _ = RUNTIME["validate"](RUNTIME["parse"](SOURCE.replace("PERIODIC XYZ", f"PERIODIC {periodic}")))
    assert any("periodic" in error for error in errors)


def test_cli_accepts_omitted_periodic_without_a_traceback(tmp_path):
    source = tmp_path / "default-periodic.inp"
    source.write_text(SOURCE.replace("   PERIODIC XYZ\n", ""), encoding="utf-8")
    result = subprocess.run([sys.executable, str(SCRIPT), str(source)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["ok"] is True


def test_cli_reports_missing_input_as_structured_failure(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "missing.inp")], capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["ok"] is False
    assert "Traceback" not in result.stderr
