import sys

sys.path.insert(0, "/app")
from stats import median  # noqa: E402


def test_even_length():
    assert median([1.75, 2.0, 9.5, 4.25]) == 3.125
