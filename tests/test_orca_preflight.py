"""Synthetic ORCA input tests; no external electronic-structure engine is run."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/tsao-dft-researcher/scripts/preflight_orca_input.py"


@pytest.fixture(scope="module")
def adapter():
    spec = importlib.util.spec_from_file_location("orca_preflight_tests", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def water(*, keywords="HF def2-SVP SP", resources="%maxcore 256", geometry=None):
    """Mathematically constructed software fixture, not measured geometry."""
    return f"# SYNTHETIC SOFTWARE TEST INPUT; NOT SCIENTIFIC DATA\n! {keywords}\n{resources}\n" + (
        geometry if geometry is not None else "* xyz 0 1\nO 0 0 0\nH 0.75 0 0.6\nH -0.75 0 0.6\n*\n"
    )


def check(adapter, tmp_path, text, **kwargs):
    source = tmp_path / "job.inp"
    source.write_text(text, encoding="utf-8")
    before = source.read_bytes()
    report = adapter.preflight(source, **kwargs)
    assert source.read_bytes() == before
    json.dumps(report, allow_nan=False)
    return report


def test_inline_input_records_raw_identity_and_explicit_settings(adapter, tmp_path):
    content = water(resources="%pal\n nprocs 2\nend\n%maxcore 256")
    report = check(adapter, tmp_path, content, available_memory_mb=1024)
    assert report["ok"], report["errors"]
    assert report["source"]["sha256"] == hashlib.sha256(content.encode()).hexdigest()
    assert report["source"]["complete"] is True
    assert report["parsed"]["atom_count"] == 3
    assert report["parsed"]["electron_count_all_electron"] == 10
    assert report["parsed"]["nprocs"] == 2
    assert report["parsed"]["total_requested_memory_mb"] == 512
    assert report["execution_performed"] is False
    assert report["scientific_acceptance"] == "EXTERNAL_HOLD"


@pytest.mark.parametrize(
    "keywords,task",
    [
        ("HF def2-SVP SP NoAutoStart NoSym", "SP"),
        ("HF def2-TZVP EnGrad VeryTightSCF", "EnGrad"),
        ("B3LYP def2-SVP RIJCOSX def2/J TightSCF DEFGRID3 Opt Freq", "OptFreq"),
        ("B3LYP def2-SVP Opt", "Opt"),
        ("B3LYP def2-SVP Freq", "Freq"),
        ("HF def2-SVP SP CPCM(Water)", "SP"),
        ("PBE0 def2-SVP SP SMD(water)", "SP"),
    ],
)
def test_planned_task_variants(adapter, tmp_path, keywords, task):
    report = check(adapter, tmp_path, water(keywords=keywords))
    assert report["ok"], report["errors"]
    assert report["parsed"]["task"] == task


def test_oh_open_shell_and_forced_scf_limit_are_explicit(adapter, tmp_path):
    text = water(
        keywords="UHF def2-SVP EnGrad VeryTightSCF",
        resources="%maxcore 256\n%scf MaxIter 1 end",
        geometry="* xyz 0 2\nO 0 0 0\nH 0 0 0.97\n*\n",
    )
    report = check(adapter, tmp_path, text)
    assert report["ok"], report["errors"]
    assert report["parsed"]["method"] == "hf"
    assert report["parsed"]["reference"] == "uhf"
    assert report["parsed"]["electron_count_all_electron"] == 9
    assert report["parsed"]["blocks"]["scf"]["maxiter"] == 1
    assert any("spin-contamination" in item for item in report["warnings"])


def test_contained_xyz_dependency_has_independent_hash(adapter, tmp_path):
    geometry = tmp_path / "molecule.xyz"
    raw = b"3\r\nSYNTHETIC SOFTWARE FIXTURE\r\nO 0 0 0\r\nH .75 0 .6\r\nH -.75 0 .6\r\n"
    geometry.write_bytes(raw)
    report = check(adapter, tmp_path, water(geometry='* xyzfile 0 1 "molecule.xyz"\n'))
    assert report["ok"], report["errors"]
    assert report["parsed"]["geometry_source"] == "xyzfile"
    assert report["dependencies"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert geometry.read_bytes() == raw


@pytest.mark.parametrize(
    "path", ["../outside.xyz", "/tmp/outside.xyz", "C:/outside.xyz", r"C:\outside.xyz", "${HOME}/m.xyz"]
)
def test_xyz_path_escape_is_rejected_without_opening(adapter, tmp_path, path):
    report = check(adapter, tmp_path, water(geometry=f'* xyzfile 0 1 "{path}"\n'))
    assert report["ok"] is False
    assert any("contained" in item for item in report["errors"])
    assert report["dependencies"] == []


def test_xyz_symlink_escape_is_rejected(adapter, tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside.xyz"
    outside.write_text("1\nSYNTHETIC\nH 0 0 0\n", encoding="utf-8")
    link = tmp_path / "escape.xyz"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    report = check(adapter, tmp_path, water(geometry="* xyzfile 0 2 escape.xyz\n"))
    assert report["ok"] is False
    assert any("escapes" in item for item in report["errors"])


def test_xyz_atom_count_mismatch_is_rejected(adapter, tmp_path):
    (tmp_path / "bad.xyz").write_text("2\nSYNTHETIC\nH 0 0 0\n", encoding="utf-8")
    report = check(adapter, tmp_path, water(geometry="* xyzfile 0 2 bad.xyz\n"))
    assert report["ok"] is False
    assert any("atom count" in item for item in report["errors"])


@pytest.mark.parametrize(
    "replacement,expected",
    [
        (("* xyz 0 1", "* xyz 0 2"), "electron count"),
        (("* xyz 0 1", "* xyz 11 1"), "positive"),
        (("* xyz 0 1", "* xyz 0 13"), "electron count"),
        (("* xyz 0 1", "* xyz 0 0"), "multiplicity"),
        (("O 0 0 0", "Xx 0 0 0"), "unknown element"),
        (("O 0 0 0", "O nan 0 0"), "finite"),
        (("O 0 0 0", "O 1e999 0 0"), "finite"),
        (("O 0 0 0", "O inf 0 0"), "finite"),
        (("O 0 0 0", "O 0 0"), "three Cartesian"),
        (("H 0.75 0 0.6", "H 0 0 0"), "coincident"),
        (("O 0 0 0", "Rb 0 0 0"), "ECP"),
        (("%maxcore 256", "%maxcore 0"), "%maxcore"),
        (("%maxcore 256", "%maxcore 256.5"), "%maxcore"),
        (("%maxcore 256", "%maxcore NaN"), "%maxcore"),
        (("%maxcore 256", ""), "%maxcore"),
        (("HF def2-SVP SP", "HF SP"), "orbital basis"),
        (("HF def2-SVP SP", "def2-SVP SP"), "method"),
        (("HF def2-SVP SP", "HF def2-SVP"), "task"),
        (("HF def2-SVP SP", "HF def2-SVP SP Opt"), "task"),
        (("HF def2-SVP SP", "HF def2-SVP SP SP"), "duplicate task"),
        (("HF def2-SVP SP", "HF def2-SVP SP OptTS"), "unsupported keyword"),
        (("HF def2-SVP SP", "HF def2-SVP SP RIJCOSX"), "def2/J"),
        (("HF def2-SVP SP", "B3LYP def2-SVP OptFreq"), "unsupported keyword"),
    ],
)
def test_scientific_and_numeric_failures_are_closed(adapter, tmp_path, replacement, expected):
    report = check(adapter, tmp_path, water().replace(*replacement))
    assert report["ok"] is False
    assert any(expected in item for item in report["errors"]), report["errors"]


def test_heavy_element_never_reports_all_electron_spin_check(adapter, tmp_path):
    report = check(adapter, tmp_path, water(geometry="* xyz 0 1\nXe 0 0 0\n*\n"))
    assert report["ok"] is False
    assert report["parsed"]["electron_count_all_electron"] is None


@pytest.mark.parametrize(
    "resources",
    [
        "%maxcore 256\n%maxcore 512",
        "%maxcore 256\n%pal nprocs 2 end\n%pal nprocs 2 end",
        "%maxcore 256\n%pal nprocs 0 end",
        "%maxcore 256\n%pal nprocs 2 nprocs 4 end",
        "%maxcore 256\n%pal nprocs 2",
        "%maxcore 256\n%pal nprocs 2 end extraneous",
        "%maxcore 256\n%scf MaxIter 20 BrokenOption true end",
        "%maxcore 256\n%base other",
    ],
)
def test_ambiguous_or_unknown_resource_syntax_rejected(adapter, tmp_path, resources):
    assert check(adapter, tmp_path, water(resources=resources))["ok"] is False


def test_pal_keyword_and_block_never_compete(adapter, tmp_path):
    report = check(
        adapter, tmp_path, water(keywords="HF def2-SVP SP PAL2", resources="%maxcore 256\n%pal nprocs 2 end")
    )
    assert report["ok"] is False
    assert any("conflicting PAL" in item for item in report["errors"])


def test_serial_default_and_pal_memory_limit(adapter, tmp_path):
    serial = check(adapter, tmp_path, water())
    assert serial["parsed"]["nprocs"] == 1
    parallel = water(keywords="HF def2-SVP SP PAL2", resources="%maxcore 384")
    boundary = check(adapter, tmp_path, parallel, available_memory_mb=1024)
    over = check(adapter, tmp_path, parallel, available_memory_mb=1023)
    assert boundary["ok"] is True
    assert over["ok"] is False
    assert any("75%" in item for item in over["errors"])


@pytest.mark.parametrize("memory", [float("nan"), float("inf"), 0, -1, True, "bad", 10**400])
def test_memory_boundary_requires_finite_positive_value(adapter, tmp_path, memory):
    report = check(adapter, tmp_path, water(), available_memory_mb=memory)
    assert report["ok"] is False
    assert any("available_memory_mb" in item for item in report["errors"])


@pytest.mark.parametrize(
    "suffix",
    [
        "$new_job\n" + water(),
        '%moinp "external.gbw"\n',
        '$include "external.inp"\n',
        "> sh\n",
        "* xyz 0 1\nHe 0 0 1\n*\n",
    ],
)
def test_compound_restart_and_executable_inputs_outside_scope(adapter, tmp_path, suffix):
    assert check(adapter, tmp_path, water() + suffix)["ok"] is False


def test_geometry_requires_closing_marker(adapter, tmp_path):
    report = check(adapter, tmp_path, water().rsplit("*", 1)[0])
    assert report["ok"] is False
    assert any("closing" in item for item in report["errors"])


def test_comments_are_not_parsed_as_execution_keywords(adapter, tmp_path):
    report = check(adapter, tmp_path, water() + "# $new_job %base attacker\n")
    assert report["ok"] is True


def test_paired_comment_retains_active_pal_tail(adapter, tmp_path):
    report = check(adapter, tmp_path, water(keywords="HF def2-SVP SP # comment # PAL32"), available_memory_mb=1024)
    assert report["parsed"]["nprocs"] == 32
    assert report["ok"] is False
    assert any("75%" in item for item in report["errors"])


def test_paired_comment_cannot_hide_unsupported_task(adapter, tmp_path):
    report = check(adapter, tmp_path, water(keywords="HF def2-SVP SP # comment # OptTS"))
    assert report["ok"] is False
    assert any("unsupported keyword" in item and "optts" in item for item in report["errors"])


@pytest.mark.parametrize(
    "line,expected",
    [
        ("! HF # comment # SP # tail", "! HF SP"),
        ("# full-line comment", ""),
        ("! HF # one # # two # SP", "! HF SP"),
        ('*xyzfile 0 1 "molecule#1.xyz" # tail', '*xyzfile 0 1 "molecule#1.xyz"'),
        ("*xyzfile 0 1 'molecule#1.xyz' # tail", "*xyzfile 0 1 'molecule#1.xyz'"),
    ],
)
def test_orca_comment_lexing(adapter, line, expected):
    assert " ".join(adapter._commentless(line).split()) == expected


@pytest.mark.parametrize("declaration", ["*xyz 0 1", "*XYZ 0 1"])
def test_compact_xyz_declaration(adapter, tmp_path, declaration):
    report = check(adapter, tmp_path, water().replace("* xyz 0 1", declaration))
    assert report["ok"] is True, report["errors"]
    assert report["parsed"]["atom_count"] == 3


def test_compact_xyzfile_with_quoted_hash_path(adapter, tmp_path):
    (tmp_path / "molecule#1.xyz").write_text("3\nSYNTHETIC\nO 0 0 0\nH .75 0 .6\nH -.75 0 .6\n")
    report = check(adapter, tmp_path, water(geometry='*XYZFILE 0 1 "molecule#1.xyz"\n'))
    assert report["ok"] is True, report["errors"]


@pytest.mark.parametrize(
    "keywords,raw,canonical",
    [
        ("B3LYP UHF def2-SVP SP", "uhf", "uks"),
        ("B3LYP RHF def2-SVP SP", "rhf", "rks"),
        ("HF UKS def2-SVP SP", "uks", "uhf"),
        ("HF RKS def2-SVP SP", "rks", "rhf"),
    ],
)
def test_hf_ks_reference_aliases_follow_explicit_method(adapter, tmp_path, keywords, raw, canonical):
    report = check(adapter, tmp_path, water(keywords=keywords))
    assert report["ok"] is True, report["errors"]
    assert report["parsed"]["reference_keyword"] == raw
    assert report["parsed"]["reference"] == canonical


@pytest.mark.parametrize("count", [1, 9, 128])
def test_only_official_simple_pal_aliases_are_supported(adapter, tmp_path, count):
    report = check(adapter, tmp_path, water(keywords=f"HF def2-SVP SP PAL{count}"))
    assert report["ok"] is False
    assert any("PAL alias" in item for item in report["errors"])
    block = check(adapter, tmp_path, water(resources=f"%maxcore 256\n%pal nprocs {count} end"))
    assert block["ok"] is True, block["errors"]
    assert block["parsed"]["nprocs"] == count


def test_simple_pal_leading_zero_is_not_an_alias(adapter, tmp_path):
    assert check(adapter, tmp_path, water(keywords="HF def2-SVP SP PAL02"))["ok"] is False


def test_frequency_temperature_and_geometry_limit(adapter, tmp_path):
    text = water(
        keywords="B3LYP def2-SVP Opt Freq",
        resources="%maxcore 256\n%geom MaxIter 30 end\n%freq Temp 298.15 end",
    )
    report = check(adapter, tmp_path, text)
    assert report["ok"] is True
    assert report["parsed"]["blocks"]["freq"]["temp"] == 298.15
    assert check(adapter, tmp_path, text.replace("Temp 298.15", "Temp -2"))["ok"] is False
    assert check(adapter, tmp_path, text.replace("Opt Freq", "SP"))["ok"] is False


def test_empty_missing_binary_and_bounded_sources(adapter, tmp_path, monkeypatch):
    empty = check(adapter, tmp_path, "")
    assert empty["ok"] is False
    missing = adapter.preflight(tmp_path / "missing.inp")
    assert missing["ok"] is False
    assert missing["source"]["sha256"] is None
    source = tmp_path / "binary.inp"
    source.write_bytes(b"\xff")
    assert adapter.preflight(source)["ok"] is False
    assert check(adapter, tmp_path, water() + "\x00")["ok"] is False
    monkeypatch.setattr(adapter, "MAX_INPUT_BYTES", 10)
    too_large = check(adapter, tmp_path, water())
    assert too_large["ok"] is False
    assert too_large["source"]["complete"] is False
    assert too_large["source"]["sha256"] is None


def test_cli_exit_code_and_json_are_consistent(tmp_path):
    source = tmp_path / "job.inp"
    source.write_text(water(), encoding="utf-8")
    command = [sys.executable, str(SCRIPT), str(source), "--json", "--available-memory-mb", "1024"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["ok"] is True
    source.write_text(water().replace("HF def2-SVP SP", "Unknown def2-SVP SP"), encoding="utf-8")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert json.loads(result.stdout)["ok"] is False
