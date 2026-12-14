def median(values):
    ordered = sorted(values)
    # BUG: even-length lists return the upper middle value
    return ordered[len(ordered) // 2]
