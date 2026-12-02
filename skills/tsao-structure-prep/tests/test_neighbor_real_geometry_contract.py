from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ENTRY_POINTS = (
    "reference_pairs",
    "numpy_pairs",
    "cell_list_pairs",
    "pairs_within_cutoff",
    "nearest_pair_distance",
)


def load_neighbors() -> Any:
    path = Path(__file__).resolve().parents[1] / "scripts" / "neighbor_list.py"
    spec = importlib.util.spec_from_file_location("real_geometry_neighbor_regression", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def call_geometry(neighbors: Any, entry_point: str, coordinates: np.ndarray, box: np.ndarray) -> Any:
    function = getattr(neighbors, entry_point)
    kwargs = {"box": box, "periodic": True}
    if entry_point == "nearest_pair_distance":
        return function(coordinates, **kwargs)
    return function(coordinates, 0.3, **kwargs)


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
@pytest.mark.parametrize("field", ["coordinates", "box"])
@pytest.mark.parametrize("representation", ["complex-array", "object-scalar"])
def test_geometry_rejects_complex_values_before_real_cast(entry_point: str, field: str, representation: str) -> None:
    neighbors = load_neighbors()
    coordinates = np.asarray([[0.0, 0.0, 0.0], [0.9, 0.0, 0.0]])
    box = np.eye(3)
    dtype = complex if representation == "complex-array" else object
    if field == "coordinates":
        coordinates = coordinates.astype(dtype)
        coordinates[1, 0] = np.complex128(0.9 + 1j)
    else:
        box = box.astype(dtype)
        box[0, 0] = np.complex128(1.0 + 1j)
    original_coordinates, original_box = coordinates.copy(), box.copy()

    with pytest.raises(ValueError, match=f"{field} must be real-valued"):
        call_geometry(neighbors, entry_point, coordinates, box)

    np.testing.assert_array_equal(coordinates, original_coordinates)
    np.testing.assert_array_equal(box, original_box)


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_real_geometry_keeps_periodic_distance_and_input_identity(entry_point: str) -> None:
    neighbors = load_neighbors()
    coordinates = np.asarray([[0.0, 0.0, 0.0], [0.9, 0.0, 0.0]])
    box = np.asarray([[1.0, 0.0, 0.0], [0.25, 1.0, 0.0], [0.0, 0.0, 1.0]])
    original_coordinates, original_box = coordinates.copy(), box.copy()
    result = call_geometry(neighbors, entry_point, coordinates, box)

    if entry_point == "nearest_pair_distance":
        assert result == pytest.approx(0.1, abs=1e-14)
    else:
        assert [(pair.i, pair.j) for pair in result.pairs] == [(0, 1)]
        assert result.pairs[0].distance_angstrom == pytest.approx(0.1, abs=1e-14)
    np.testing.assert_array_equal(coordinates, original_coordinates)
    np.testing.assert_array_equal(box, original_box)
