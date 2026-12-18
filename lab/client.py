"""Subject-bound v1 client. Never follows redirects or accepts model-supplied URLs."""

import json
from http.client import HTTPConnection
from urllib.parse import quote

from authorization_reply import solve as classify_authorization


class _ObjectPairs(list):
    """Preserve every decoded JSON key and distinguish objects from arrays."""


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
            return json.load(response)
        finally:
            conn.close()

    def list_tools(self, kind):
        if kind not in ("lookup", "search", "inventory", "ticket"):
            raise ValueError("kind")
        items = []
        for offset in range(0, 1000, 100):
            page = self.get(f"/tools?type={kind}&limit=100&offset={offset}")
            items.extend(page["items"])
            if len(items) == page["total"]:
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
