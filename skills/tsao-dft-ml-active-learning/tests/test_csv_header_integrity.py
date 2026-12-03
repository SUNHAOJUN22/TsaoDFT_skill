from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["sample_id", "parent_id", "target", "method_fingerprint", "fidelity", "split"]
VALUES = ["S1", "P1", "1.0", "DFT-A", "DFT", "train"]


def write_dataset(path: Path, duplicate: str | None = None) -> None:
    fields = FIELDS.copy()
    values = VALUES.copy()
    if duplicate is not None:
        index = fields.index(duplicate)
        fields.insert(index, duplicate)
        values.insert(index, "NaN" if duplicate == "target" else "CONFLICTING-VALUE")
    else:
        fields.append("descriptor,quoted")
        values.append("retained,exactly")
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        writer.writerow(values)


@pytest.mark.parametrize("column", FIELDS)
def test_dataset_validator_rejects_duplicate_header_before_normalization(tmp_path: Path, column: str) -> None:
    dataset = tmp_path / "ambiguous.csv"
    write_dataset(dataset, column)
    original = dataset.read_bytes()
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/validate_dft_dataset.py"), str(dataset)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert "duplicate CSV headers" in " ".join(report["errors"])
    assert dataset.read_bytes() == original
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("column", ["parent_id", "target", "method_fingerprint"])
def test_group_split_rejects_duplicate_header_without_replacing_outputs(tmp_path: Path, column: str) -> None:
    dataset = tmp_path / "ambiguous.csv"
    write_dataset(dataset, column)
    original = dataset.read_bytes()
    output = tmp_path / "splits"
    output.mkdir()
    preserved = {}
    for name in ("train", "valid", "test"):
        path = output / f"{name}.csv"
        preserved[path] = f"prior-{name}\n".encode()
        path.write_bytes(preserved[path])
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/group_split.py"),
            str(dataset),
            "--group",
            "parent_id",
            "--out-dir",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "duplicate CSV headers" in " ".join(json.loads(result.stdout)["errors"])
    assert dataset.read_bytes() == original
    assert all(path.read_bytes() == content for path, content in preserved.items())
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("script", ["validate_dft_dataset.py", "group_split.py"])
def test_unique_quoted_csv_header_and_payload_remain_accepted(tmp_path: Path, script: str) -> None:
    dataset = tmp_path / "valid.csv"
    write_dataset(dataset)
    output = tmp_path / "splits"
    command = [sys.executable, str(ROOT / "scripts" / script), str(dataset)]
    if script == "group_split.py":
        command += ["--group", "parent_id", "--out-dir", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    if script == "validate_dft_dataset.py":
        assert json.loads(result.stdout)["ok"] is True
    else:
        with dataset.open(encoding="utf-8", newline="") as handle:
            expected = list(csv.DictReader(handle))
        actual: list[dict[str, str]] = []
        for name in ("train", "valid", "test"):
            with (output / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
                actual.extend(csv.DictReader(handle))
        assert actual == expected
