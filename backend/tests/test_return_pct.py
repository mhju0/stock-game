import pytest

from app.services.valuation_service import return_pct


@pytest.mark.parametrize("starting,current,expected", [
    (200, 250, 25.0), (3, 2, -33.33), (100, 100, 0.0), (None, 5, None), (5, None, None), (0, 5, None),
])
def test_return_pct(starting, current, expected):
    assert return_pct(starting, current) == expected


def test_a_zero_start_shows_what_the_caller_asks_for_only_when_values_are_known():
    assert return_pct(0, 5, when_zero=0) == 0
    assert return_pct(0, None, when_zero=0) is None
    assert return_pct(None, 5, when_zero=0) is None
