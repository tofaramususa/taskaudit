import sys

sys.path.insert(0, "/app")
from stats import median  # noqa: E402


def test_even_length():
    assert median([4, 1, 3, 2]) == 2.5
