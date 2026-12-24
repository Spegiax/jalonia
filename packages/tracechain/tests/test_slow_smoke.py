import pytest


@pytest.mark.slow
def test_slow_marker_is_collected_and_runs() -> None:
    assert 1 + 1 == 2
