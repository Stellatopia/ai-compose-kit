"""MAC-DAY-1218 M16 (AI #77): the two-tool catalog must be read whole or not at all.

The real ``Client`` over a stand-in for its one HTTP connection; nothing listens on a port. Lead
measured that ``list_tools('inventory')`` accepted ``total=True``, ``items`` as a string and
records of type ``ticket``, and that with a repeated identifier across two pages the caller could
adopt the first, stale version.
"""

import json
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import client as client_module
from buddy import Run
from client import Client

SECRET = "synthetic-private-detail-7f3a"
PROPOSAL = json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "R77"}})
ROWS = [{"id": "inventory.lookup", "version": 1}]


def tool(number, kind="inventory", version=1, **changes):
    return {
        "id": f"tool-{number:03d}",
        "type": kind,
        "version": version,
        "attributes": {"warehouse": "W9"},
    } | changes


def rows(count, kind="inventory"):
    return [tool(number, kind) for number in range(count)]


class Response:
    def __init__(self, status, body):
        self.status = status
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def read(self, *args):
        return self.body


class Connection:
    """Answers each request from ``replies(path, query)`` and records what was asked."""

    replies = None
    asked = None

    def __init__(self, host, port, timeout=None):
        assert (host, timeout) == ("127.0.0.1", 3)

    def request(self, method, path, headers=None):
        Connection.asked.append((method, path, dict(headers or {})))

    def getresponse(self):
        query = parse_qs(urlsplit(Connection.asked[-1][1]).query)
        status, body = Connection.replies(Connection.asked[-1][1], query)
        return Response(status, body)

    def close(self):
        pass


def serving(replies):
    Connection.replies = replies
    Connection.asked = []
    return mock.patch.object(client_module, "HTTPConnection", Connection)


def pages(total, items):
    """A correct catalog: each page holds what the fixed limit and offset ask for."""
    items = list(items)

    def reply(path, query):
        if urlsplit(path).path != "/tools":
            return 200, {"allowed": True}
        offset = int(query["offset"][0])
        return 200, {"items": items[offset : offset + 100], "total": total}

    return reply


def offsets():
    return [int(parse_qs(urlsplit(path).query)["offset"][0]) for _m, path, _h in Connection.asked]


def paths():
    return [path for _m, path, _h in Connection.asked]


def is_tools(path):
    return urlsplit(path).path == "/tools"


class ClientCase(unittest.TestCase):
    def client(self):
        return Client(65000, "synthetic-capability")

    def refused(self, reply, kind="inventory"):
        """The catalog is refused with a fixed ValueError that echoes nothing of the response."""
        with serving(reply), self.assertRaises(ValueError) as raised:
            self.client().list_tools(kind)
        message = str(raised.exception)
        self.assertIn(message, {"invalid catalog", "kind", "incomplete inventory"})
        self.assertNotIn(SECRET, message)
        self.assertNotIn("tool-", message)
        return message


class Catalog(ClientCase):
    def test_zero_one_one_hundred_one_hundred_one_and_one_thousand(self):
        for total, count in [(0, 1), (1, 1), (100, 1), (101, 2), (1000, 10)]:
            with self.subTest(total=total):
                items = rows(total)
                with serving(pages(total, items)):
                    found = self.client().list_tools("inventory")
                self.assertEqual(found, {"total": total, "items": items})
                self.assertEqual(offsets(), list(range(0, 100 * count, 100)))

    def test_every_request_is_one_fixed_page_of_the_requested_kind(self):
        with serving(pages(101, rows(101))):
            self.client().list_tools("inventory")
        for method, path, headers in Connection.asked:
            self.assertEqual(method, "GET")
            self.assertEqual(headers, {"Authorization": "Bearer synthetic-capability"})
        self.assertTrue(all(path.startswith("/tools?type=inventory&limit=100&offset=") for path in paths()))
        with serving(pages(101, rows(101, "ticket"))):
            self.assertEqual(self.client().list_tools("ticket")["items"], rows(101, "ticket"))
        with self.assertRaises(ValueError):
            self.client().list_tools("other")

    def test_a_page_that_is_not_a_page_is_refused(self):
        for page in [
            [],
            None,
            SECRET,
            {},
            {"items": []},
            {"total": 0},
            {"items": [], "total": 0} | {"items": [tool(0)]},  # a repeated key
            {"items": [tool(0)], "total": "1"},
            {"items": [tool(0)], "total": 1.0},
            {"items": [tool(0)], "total": True},
            {"items": [], "total": -1},
            {"items": [], "total": 1001},
        ]:
            with self.subTest(page=page):
                self.assertEqual(self.refused(lambda path, query, page=page: (200, page)), "invalid catalog")

    def test_a_body_that_cannot_be_read_is_refused(self):
        for body in [
            b"",
            b"{not json",
            b"\xff\xfe",
            ("<html>" + SECRET + "</html>").encode(),
            b"[" * 20000 + b"]" * 20000,
        ]:
            with self.subTest(body=body[:16]):
                self.assertEqual(self.refused(lambda path, query, body=body: (200, body)), "invalid catalog")

    def test_a_status_that_is_not_200_keeps_its_own_meaning(self):
        # The catalog was not served. That is not an invalid catalog and is not reported as one.
        with (
            serving(lambda path, query: (403, {"items": [tool(0)], "total": 1})),
            self.assertRaises(PermissionError),
        ):
            self.client().list_tools("inventory")

    def test_items_must_be_a_list_as_long_as_the_total_says(self):
        full = rows(100)
        for page in [
            {"items": full[:3], "total": 5},  # a page that stops early
            {"items": full, "total": 50},  # more than the total announced
            {"items": "tool-000", "total": 1},
            {"items": {"0": tool(0)}, "total": 1},
        ]:
            with self.subTest(page=str(page)[:40]):
                self.assertEqual(self.refused(lambda path, query, page=page: (200, page)), "invalid catalog")

    def test_a_second_page_that_is_wrong_is_refused(self):
        full = rows(101)
        for second in [
            {"items": [], "total": 101},
            {"items": full[100:] * 2, "total": 101},
            {"items": full[:100], "total": 101},
        ]:
            with self.subTest(second=len(second["items"])):

                def reply(path, query, second=second):
                    if not is_tools(path):
                        return 200, {"allowed": True}
                    return (
                        (200, {"items": full[:100], "total": 101})
                        if int(query["offset"][0]) == 0
                        else (200, second)
                    )

                self.assertEqual(self.refused(reply), "invalid catalog")
                self.assertEqual(len(offsets()), 2)

    def test_a_total_that_changes_between_pages_is_refused(self):
        def reply(path, query):
            if not is_tools(path):
                return 200, {"allowed": True}
            first = int(query["offset"][0]) == 0
            return (
                (200, {"items": rows(100), "total": 150})
                if first
                else (200, {"items": [tool(100)], "total": 101})
            )

        self.assertEqual(self.refused(reply), "invalid catalog")

    def test_an_item_that_is_not_a_record_of_the_requested_kind_is_refused(self):
        for bad in [
            None,
            SECRET,
            "tool-000",
            [],
            {"type": "inventory", "version": 1},  # no identifier
            {"id": "tool-000", "version": 1},  # no type
            tool(0, id=""),
            tool(0, id="   "),
            tool(0, id=5),
            tool(0, id=True),
            tool(0, kind="ticket"),
            tool(0, kind="Inventory"),
            tool(0, version=0),
            tool(0, version=-1),
            tool(0, version=True),
            tool(0, version="1"),
            tool(0, version=1.0),
            tool(0, version=None),
        ]:
            with self.subTest(item=bad):
                page = {"items": [bad], "total": 1}
                self.assertEqual(self.refused(lambda path, query, page=page: (200, page)), "invalid catalog")

    def test_an_identifier_that_repeats_is_refused_on_one_page_and_across_pages(self):
        same_page = {"items": [tool(1), tool(1, version=2)], "total": 2}
        self.assertEqual(self.refused(lambda path, query: (200, same_page)), "invalid catalog")

        def stale(path, query):
            if not is_tools(path):
                return 200, {"allowed": True}
            # The second page repeats the first identifier with a newer version.
            first = int(query["offset"][0]) == 0
            return (
                (200, {"items": rows(100), "total": 101})
                if first
                else (200, {"items": [tool(0, version=9)], "total": 101})
            )

        self.assertEqual(self.refused(stale), "invalid catalog")

    def test_a_field_that_repeats_inside_the_response_is_refused(self):
        for raw in [
            b'{"items": [{"id": "tool-000", "type": "inventory", "version": 1, "attributes": {"warehouse": "W9", "warehouse": "W1"}}], "total": 1}',
            b'{"items": [{"id": "tool-000", "id": "tool-001", "type": "inventory", "version": 1}], "total": 1}',
            b'{"items": [], "total": 1, "total": 1}',
            b'{"items": [[{"a": 1, "a": 2}]], "total": 1}',
        ]:
            with self.subTest(raw=raw[:40]):
                self.assertEqual(self.refused(lambda path, query, raw=raw: (200, raw)), "invalid catalog")


class ThroughRun(ClientCase):
    def stale(self, path, query):
        if not is_tools(path):
            return 200, {"allowed": True}
        first = int(query["offset"][0]) == 0
        return (
            (200, {"items": rows(100), "total": 101})
            if first
            else (200, {"items": [tool(0, version=9)], "total": 101})
        )

    def test_an_invalid_catalog_leads_to_no_authorization_and_no_call_and_leaves_a_trace(self):
        adapter = mock.Mock(return_value="synthetic")
        run = Run("m16-run")
        with serving(self.stale), self.assertRaises(ValueError):
            run.execute(PROPOSAL, ROWS, self.client(), adapter)
        adapter.assert_not_called()
        self.assertEqual(run.executions, 0)
        self.assertTrue(all(is_tools(path) for path in paths()))  # nothing beyond the catalog was asked
        # The failed run and its failed step are both on the trace.
        self.assertEqual(
            [(event["status"], event["error"]) for event in run.receipt()["events"]],
            [("failed", "TOOL_ERROR"), ("failed", "TOOL_ERROR")],
        )

    def test_a_half_read_catalog_is_never_returned(self):
        seen = []
        with serving(self.stale):
            try:
                self.client().list_tools("inventory")
            except ValueError as refused:
                seen.append(str(refused))
        self.assertEqual(seen, ["invalid catalog"])  # not the hundred items of the first page

    def test_a_valid_catalog_still_authorizes_and_calls(self):
        adapter = mock.Mock(return_value="synthetic")
        run = Run("m16-run-ok")
        inventory = [
            {"id": "inventory.lookup", "type": "inventory", "version": 1} | tool(0, id="inventory.lookup")
        ]
        with serving(pages(1, inventory)):
            result = run.execute(PROPOSAL, ROWS, self.client(), adapter)
        self.assertEqual(result, "synthetic")
        adapter.assert_called_once_with("inventory.lookup", 1, {"sku": "R77"})
        self.assertEqual(run.receipt()["events"][0]["error"], None)

    def test_the_authorization_path_is_untouched(self):
        client = self.client()
        with serving(lambda path, query: (200, {"allowed": True})):
            self.assertTrue(client.authorize("inventory.lookup", 1))
        with serving(lambda path, query: (200, {"allowed": False})):
            self.assertFalse(client.authorize("inventory.lookup", 1))
        with serving(lambda path, query: (200, b'{"allowed": true, "allowed": true}')):
            self.assertFalse(client.authorize("inventory.lookup", 1))  # a repeated member is no permit
        self.assertFalse(client.authorize("inventory.lookup", True))
        self.assertFalse(client.authorize("inventory.lookup", 0))
        with serving(lambda path, query: (403, b"")):
            self.assertFalse(client.authorize("inventory.lookup", 1))
