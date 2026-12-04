import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))

from fuzz import fuzz  # noqa: E402


def test_generated_programs_are_accepted_run_cleanly_and_mutants_are_rejected() -> None:
    s = fuzz(range(1000, 1025), every=3, log=False)
    assert s["accepted"] == s["programs"] == 25
    assert s["type_errors"] == 0 and s["other_exceptions"] == 0
    assert s["mutants"] > 100
    assert s["missed"] == 0 and s["wrong_error"] == 0
    assert s["rejected"] >= 0.9 * s["mutants"]
