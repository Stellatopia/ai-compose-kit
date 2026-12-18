"""Controlled #77 fixture. The model supplies proposals, never authority or tool results."""


def can_shrink(status, same_cursor, smaller):
    return status == "too_large" and same_cursor and smaller


def can_follow(status, offered, proposed, seen):
    if status != "ok":
        return False
    if offered is None or proposed is None:
        return False
    if len(offered) == 0:
        return False
    if offered != proposed:
        return False
    return offered not in seen


def read_pages(region, proposals, authorize, tool, budget):
    rows, seen = [], []
    status, offered, previous, limit = None, None, None, 0
    if type(budget) is not int or budget < 1:
        return [], "budget"
    for _ in range(budget):
        item = next(proposals, None)
        if item is None:
            return [], "incomplete"
        if type(item) not in (tuple, list) or len(item) != 3:
            return [], "invalid"
        proposed_region, cursor, size = item
        if (
            type(proposed_region) is not str
            or proposed_region != region
            or (cursor is not None and type(cursor) is not str)
            or type(size) is not int
            or size < 1
        ):
            return [], "invalid"
        if not seen:
            if cursor is not None:
                return [], "invalid"
        elif not (
            can_shrink(status, cursor == previous, size < limit)
            or (size == limit and can_follow(status, offered, cursor, seen))
        ):
            return [], "invalid"
        if authorize() is not True:
            return [], "denied"
        status, records, offered = tool(region, cursor, size)
        seen.append(cursor)
        previous, limit = cursor, size
        if status == "too_large":
            continue
        if status != "ok":
            return [], "failed"
        rows.extend(records)
        if offered is None:
            return rows, "done"
        if offered in seen:
            return [], "cycle"
    return [], "budget"
