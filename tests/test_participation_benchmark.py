"""Check the development-only participation replay without packaging its fixtures."""

from pathlib import Path
from runpy import run_path


def test_december_payment_and_discovery_replay():
    runner = Path(__file__).resolve().parents[1] / "benchmarks" / "participation.py"
    result = run_path(str(runner))["evaluate"]()
    assert result["cases"] >= 6
    assert not result["errors"], result["errors"]
    assert result["correct"] == dict.fromkeys(("fee_eur", "support", "tier", "onsite"), result["cases"])
    discovery = result["discovery"]
    assert discovery["input"] >= 7 and discovery["targets"] >= 4
    assert discovery["retained"] >= 3
    assert set(discovery["missed"]) <= {"https://iaifi.org/phd-summer-school"}
    assert not discovery["unexpected"]
