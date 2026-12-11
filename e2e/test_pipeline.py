"""The suite end to end: two runs of e2e/pipeline.py give the same bytes, and the analysis finds the truth.

Needs every package of the suite installed (see e2e/README.md); skipped otherwise.

    pytest e2e
    E2E_STRICT=1 pytest e2e      # also hold the hashes to e2e/expected.json (same platform and versions)
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
NEEDED = ("mesofield", "mesomap", "datakit", "databench", "paperkit")
missing = [name for name in NEEDED if importlib.util.find_spec(name) is None]
pytestmark = pytest.mark.skipif(bool(missing), reason=f"the suite is not installed: {', '.join(missing)}")

sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    root = tmp_path_factory.mktemp("e2e")
    return pipeline.run(root / "a"), pipeline.run(root / "b")


def test_every_check_passes(runs):
    first, _ = runs
    assert first["checks"] == {
        "lag_within_tolerance_of_truth": True,
        "npz_equals_nwb": True,
        "receipt_clock_off_by_receipt_latency": True,
    }


def test_two_runs_give_the_same_bytes(runs):
    first, second = runs
    assert first["hashes"] == second["hashes"]


def test_describe_fits_in_40_lines(runs):
    first, _ = runs
    assert len(first["describe"]) <= 40
    assert first["describe"][-1].startswith("next")


@pytest.mark.skipif(os.environ.get("E2E_STRICT") != "1", reason="set E2E_STRICT=1 to compare with expected.json")
def test_hashes_match_the_reference(runs):
    first, _ = runs
    expected = json.loads((HERE / "expected.json").read_text())
    assert first["hashes"] == expected["hashes"]
