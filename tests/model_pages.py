"""Minimal synthetic metadata boundary for the paginated tool fixture."""

from string import ascii_letters, digits

from page_feedback import read_pages


def cursor_safe(token):
    return 1 <= len(token) <= 64 and all(c in ascii_letters + digits + "-_" for c in token)


def consistent_page(status, has_rows, has_cursor):
    if status == "ok":
        return True
    if status == "too_large":
        return has_rows is False and has_cursor is False
    return False


def model_pages(region, model, authorize, tool, budget):
    """Drive the existing bounded reader. The fixture trusts only the host's tool binding."""
    feedback = None

    def proposals():
        while True:
            yield model(feedback)

    def guarded(*args):
        nonlocal feedback
        reply = tool(*args)
        if type(reply) not in (tuple, list) or len(reply) != 3:
            return "failed", [], None
        status, rows, cursor = reply
        if (
            type(status) is not str
            or type(rows) is not list
            or (cursor is not None and (type(cursor) is not str or not cursor_safe(cursor)))
            or not consistent_page(status, bool(rows), cursor is not None)
        ):
            return "failed", [], None
        feedback = {"status": status, "cursor": cursor, "limit": args[2]}
        return status, rows, cursor

    return read_pages(region, proposals(), authorize, guarded, budget)
