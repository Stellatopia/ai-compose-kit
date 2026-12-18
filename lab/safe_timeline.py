"""Safe timeline of reconciled executions for AI #77.

``project`` turns validated receipts
``[run, number, version, region, sku, limit, cursor, start_ms, finish_ms]``
into ``[number, parent, changed, elapsed, gap]`` rows: the call number, the
number of the prior execution or None for the first, the names of the
parameters that differ from that prior execution in the fixed order sku,
limit, cursor, ``finish_ms - start_ms`` and the start offset from the prior
finish or None for the first. Only metrics and parameter names are emitted,
never a run, region, sku, cursor or any other raw value.
"""

_PARAMETERS = ((4, "sku"), (5, "limit"), (6, "cursor"))


def project(rows):
    """Return the timeline rows of the validated receipts ``rows``."""
    timeline = []
    previous = None
    for row in rows:
        start = row[7]
        finish = row[8]
        if previous is None:
            timeline.append([row[1], None, [], finish - start, None])
        else:
            changed = [name for index, name in _PARAMETERS if row[index] != previous[index]]
            timeline.append([row[1], previous[1], changed, finish - start, start - previous[8]])
        previous = row
    return timeline
