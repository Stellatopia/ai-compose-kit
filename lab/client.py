"""Subject-bound v1 client. Never follows redirects or accepts model-supplied URLs."""

import json
from http.client import HTTPConnection
from urllib.parse import quote

from authorization_reply import solve as classify_authorization


class _ObjectPairs(list):
    """Preserve every decoded JSON key and distinguish objects from arrays."""


PAGE = 100  # the fixed size of one catalog page
LIMIT = 1000  # the most items the client reads


def _unique_pairs(pairs):
    """Decode one JSON object for a catalog read, refusing a key that appears twice.

    Used for every object of the reply, nested ones included, so a field cannot be repeated to
    hide or replace a value.
    """
    decoded = {}
    for key, value in pairs:
        if key in decoded:
            raise ValueError("repeated key")
        decoded[key] = value
    return decoded


def _page(get, path):
    """One catalog page as an object, or the fixed error: nothing of the reply is repeated."""
    try:
        page = get(path)
    except PermissionError:
        raise  # the catalog was not served at all: the caller keeps that meaning
    except (ValueError, TypeError, RecursionError):
        raise ValueError("invalid catalog") from None
    if type(page) is not dict:
        raise ValueError("invalid catalog")
    return page


def _record_ok(record, kind, seen):
    if type(record) is not dict:
        return False
    identifier = record.get("id")
    version = record.get("version")
    return (
        type(identifier) is str
        and bool(identifier.strip())
        and identifier not in seen
        and record.get("type") == kind
        and type(version) is int
        and version >= 1
    )


class Client:
    def __init__(self, port, capability):
        self.port = port
        self.capability = capability

    def get(self, path, *, authorization=False):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request("GET", path, headers={"Authorization": "Bearer " + self.capability})
            response = conn.getresponse()
            if response.status != 200:
                raise PermissionError()
            if authorization:
                data = json.load(response, object_pairs_hook=_ObjectPairs)
                return [list(pair) for pair in data] if isinstance(data, _ObjectPairs) else None
            return json.load(response, object_pairs_hook=_unique_pairs)
        finally:
            conn.close()

    def list_tools(self, kind):
        """The whole catalog of one kind, or one fixed ValueError and nothing of it.

        The catalog is read in fixed pages of 100. Every page must be an object whose ``total``
        is the same whole number from 0 to 1000 and whose ``items`` is a list exactly as long as
        that total leaves for the page. Every item must be an object with an identifier that is a
        non-blank string not seen before, a ``type`` equal to the kind asked for, and a positive
        integer ``version``. A catalog that breaks any of this is refused as a whole: no half of
        it is returned, so no caller can adopt a record that a later page replaces.
        """
        if kind not in ("lookup", "search", "inventory", "ticket"):
            raise ValueError("kind")
        items, seen, total = [], set(), None
        for offset in range(0, LIMIT, PAGE):
            page = _page(self.get, f"/tools?type={kind}&limit={PAGE}&offset={offset}")
            announced, records = page.get("total"), page.get("items")
            if (
                type(announced) is not int
                or not 0 <= announced <= LIMIT
                or (total is not None and announced != total)
                or type(records) is not list
                or len(records) != min(PAGE, announced - offset)
            ):
                raise ValueError("invalid catalog")
            total = announced
            for record in records:
                if not _record_ok(record, kind, seen):
                    raise ValueError("invalid catalog")
                seen.add(record["id"])
                items.append(record)
            if len(items) == total:
                return {"total": len(items), "items": items}
        raise ValueError("incomplete inventory")

    def authorize(self, tool_id, version):
        if type(version) is not int or version < 1:
            return False
        try:
            data = self.get(
                f"/tools/{quote(tool_id, safe='')}/versions/{version}/authorize", authorization=True
            )
        except (PermissionError, ValueError, RecursionError):
            return False
        return classify_authorization(data) == "permitted"
