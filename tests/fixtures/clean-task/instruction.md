`/app/stats.py` has a `median(values)` function. Users report it returns the wrong
result for lists with an even number of items.

Fix it so that for an even-length list it returns the mean of the two middle values
after sorting. Odd-length lists must keep working. Raise `ValueError` for an empty list.
