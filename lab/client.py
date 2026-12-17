"""Subject-bound v1 client. Never follows redirects or accepts model-supplied URLs."""

import json
from http.client import HTTPConnection
from urllib.parse import quote


class Client:
    def __init__(self, port, capability):
        self.port = port
        self.capability = capability

    def get(self, path):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request("GET", path, headers={"Authorization": "Bearer " + self.capability})
            response = conn.getresponse()
            if response.status != 200:
                raise PermissionError()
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
            data = self.get(f"/tools/{quote(tool_id, safe='')}/versions/{version}/authorize")
        except PermissionError:
            return False
        return data.get("allowed") is True
