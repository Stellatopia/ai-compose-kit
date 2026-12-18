"""Ambiguous JSON on the real caller path, with an independent adapter counter."""

import io
import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from buddy import Run
from client import Client
from order_audit import TOOLS
from s02 import ToolInvokeError
from test_choices import ROWS, choice


class AuthorizationBoundary(unittest.TestCase):
    def test_only_unambiguous_authority_can_execute(self):
        for data in [
            b'{"allowed":true}',
            b'{"allowed":false}',
            b'{"allowed":false,"allowed":true}',
            b'{"allowed":true,"allowed":false}',
            b'{"allowed":true,"allowed":true}',
            rb'{"allowed":false,"\u0061llowed":true}',
            b'{"allowed":1}',
            b'{"allowed":"true"}',
            b'{"allowed":true,"extra":false}',
            b'[["allowed",true]]',
            b"null",
            b"{",
        ]:
            with self.subTest(data=data):
                run = Run(str(uuid4()))
                adapter = Mock(return_value="OK")
                client = Client(1234, "synthetic")
                response = io.BytesIO(data)
                response.status = 200
                page = {"items": [next(t for t in TOOLS if t["id"] == "inventory.lookup")]}
                permitted = data == b'{"allowed":true}'
                with (
                    patch("client.HTTPConnection") as http,
                    patch.object(client, "list_tools", return_value=page),
                ):
                    http.return_value.getresponse.return_value = response
                    if permitted:
                        self.assertEqual(run.execute(json.dumps(choice(0)), ROWS, client, adapter), "OK")
                    else:
                        with self.assertRaises(ToolInvokeError):
                            run.execute(json.dumps(choice(0)), ROWS, client, adapter)
                self.assertEqual(adapter.call_count, int(permitted))
                self.assertEqual(run.receipt()["executions"], int(permitted))
                self.assertEqual(
                    [e["status"] for e in run.receipt()["events"]], ["ok" if permitted else "failed"] * 2
                )
