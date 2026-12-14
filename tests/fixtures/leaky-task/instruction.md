Fix `median(values)` in `/app/stats.py` for even-length lists.
For example `median([1.75, 2.0, 9.5, 4.25])` should return 3.125.

Hint: the fix is

    return (ordered[mid - 1] + ordered[mid]) / 2
