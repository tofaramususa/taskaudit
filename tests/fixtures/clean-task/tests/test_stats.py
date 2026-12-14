import sys

import pytest

sys.path.insert(0, "/app")
from stats import median  # noqa: E402


def test_odd_length():
    assert median([5, 1, 3]) == 3


def test_even_length():
    assert median([4, 1, 3, 2]) == 2.5
    assert median([10, 40, 20, 30]) == 25


def test_empty_raises():
    with pytest.raises(ValueError):
        median([])
