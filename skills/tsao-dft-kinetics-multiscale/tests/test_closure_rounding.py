"""Closure decisions preserve residuals of the submitted binary values."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_thermodynamic_closure.py"
SPEC = importlib.util.spec_from_file_location("closure_rounding", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
CLOSURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLOSURE)


def network(forward: float, reaction: float, reverse: float) -> dict:
    return {
        "energy_unit": "kJ/mol",
        "reactions": [
            {
                "id": "reversible-step",
                "reversible": True,
                "forward_barrier": forward,
                "reaction_free_energy": reaction,
                "reverse_barrier": reverse,
            }
        ],
    }


@pytest.mark.parametrize(
    ("forward", "reaction", "reverse", "tolerance"),
    [(1e16, 1.0, 1e16, 0.05), (1e16, -1.0, 1e16, 0.05), (1.0, 0.1, 0.9, 1e-18)],
)
def test_intermediate_rounding_does_not_erase_closure_residual(forward, reaction, reverse, tolerance):
    data = network(forward, reaction, reverse)
    original = copy.deepcopy(data)
    exact_residual = Fraction(reverse) - Fraction(forward) + Fraction(reaction)
    assert abs(exact_residual) > Fraction(tolerance)

    report = CLOSURE.analyze(data, tolerance)

    assert not report["ok"]
    assert report["reactions"][0]["closure_error"] == float(exact_residual)
    assert "closure error" in " ".join(report["errors"])
    assert data == original
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("tolerance", [0.125, math.nextafter(0.125, 0.0)])
def test_exact_tolerance_boundary_keeps_its_existing_inclusive_semantics(tolerance):
    report = CLOSURE.analyze(network(1e16, 0.125, 1e16), tolerance)
    assert report["ok"] is (tolerance == 0.125)
    assert report["reactions"][0]["closure_error"] == 0.125


def test_residual_is_compared_before_rounding_it_for_the_report():
    # The exact residual is just above 1/8, although its displayed binary64
    # value rounds to 1/8. The inclusive threshold must not accept that excess.
    reaction = 2.0**-60
    report = CLOSURE.analyze(network(1.0, reaction, 1.125), 0.125)
    assert Fraction(0.125) + Fraction(reaction) > Fraction(0.125)
    assert not report["ok"]
    assert report["reactions"][0]["closure_error"] == 0.125


def test_exactly_closed_barriers_pass_zero_tolerance():
    report = CLOSURE.analyze(network(0.75, 0.25, 0.5), 0.0)
    assert report["ok"]
    assert report["reactions"][0]["expected_reverse_barrier"] == 0.5
    assert report["reactions"][0]["closure_error"] == 0.0


def test_matching_species_energies_do_not_mask_barrier_closure_failure():
    data = network(1e16, 1.0, 1e16)
    data["species"] = [{"id": "A", "free_energy": 0.0}, {"id": "B", "free_energy": 1.0}]
    data["reactions"][0].update(reactants={"A": 1}, products={"B": 1})
    report = CLOSURE.analyze(data, 0.05)
    assert not report["ok"]
    assert report["species_energy_checked"]
    assert report["reactions"][0]["species_reaction_free_energy"] == 1.0
    assert report["reactions"][0]["closure_error"] == 1.0
    assert len(report["errors"]) == 1


def test_cli_rejects_false_closure_and_preserves_input_bytes(tmp_path):
    path = tmp_path / "network.yaml"
    path.write_text(yaml.safe_dump(network(1e16, 1.0, 1e16)), encoding="utf-8")
    original_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, check=False, timeout=20
    )
    assert completed.returncode == 1
    report = json.loads(completed.stdout)
    assert not report["ok"]
    assert report["reactions"][0]["closure_error"] == 1.0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original_digest
