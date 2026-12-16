import json
import unittest
import s01  # noqa: E402

MANIFEST = json.dumps(
    {
        "schema_version": 1,
        "tools": [
            {"id": "tool.read", "name": "Read a file"},
            {"id": "tool.write", "name": "Write a file"},
            {"id": "tool.search", "name": "Search the library"},
        ],
        "skills": [
            {"id": "skill.summarize", "requires": ["tool.read"], "uses": []},
            {"id": "skill.report", "requires": ["tool.write"], "uses": ["skill.summarize"]},
            {"id": "skill.research", "requires": ["tool.search"], "uses": ["skill.summarize"]},
        ],
    }
).encode()


class FakeClient:
    def __init__(self, items, allowed=True):
        self.items, self.allowed, self.calls = items, allowed, []

    def list_tools(self, kind):
        return {"items": self.items, "total": len(self.items)}

    def authorize(self, tool_id, version):
        self.calls.append((tool_id, version))
        return self.allowed


class DiscoverTest(unittest.TestCase):
    def test_positive_lookup(self):
        client = FakeClient(
            [{"id": "tool.read", "type": "lookup", "version": 1, "attributes": {"max_length": 32}}]
        )
        self.assertEqual(
            s01.discover(client, "lookup", MANIFEST, ["skill.summarize"]), [{"id": "tool.read", "version": 1}]
        )
        self.assertEqual(client.calls, [("tool.read", 1)])

    def test_unknown_skill(self):
        client = FakeClient([{"id": "tool.read", "type": "lookup", "version": 1}])
        self.assertEqual(s01.discover(client, "lookup", MANIFEST, ["skill.nope"]), [])
        self.assertEqual(client.calls, [])

    def test_unauthorized_dropped(self):
        client = FakeClient([{"id": "tool.read", "type": "lookup", "version": 1}], allowed=False)
        self.assertEqual(s01.discover(client, "lookup", MANIFEST, ["skill.summarize"]), [])

    def test_no_type_match(self):
        client = FakeClient([{"id": "tool.read", "type": "lookup", "version": 1}])
        self.assertEqual(s01.discover(client, "search", MANIFEST, ["skill.summarize"]), [])

    def test_manifest_order_and_filtering(self):
        client = FakeClient(
            [
                {"id": "tool.search", "type": "search", "version": 2, "attributes": {"limit": 5}},
                {"id": "tool.read", "type": "lookup", "version": 1},
                {"id": "tool.write", "type": "search", "version": 0},
            ]
        )
        self.assertEqual(
            s01.discover(client, "search", MANIFEST, ["skill.research", "skill.report"]),
            [{"id": "tool.search", "version": 2}],
        )

    def test_empty_and_malformed_fail_closed(self):
        client = FakeClient([])
        self.assertEqual(s01.discover(client, "lookup", MANIFEST, []), [])
        self.assertEqual(s01.discover(client, "lookup", b"{not json", ["skill.summarize"]), [])


if __name__ == "__main__":
    unittest.main()
