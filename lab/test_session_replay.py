import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from bridge import catalog_fixture
from buddy import Session
from s02 import ToolInvokeError


def test_replay():
    with catalog_fixture() as (admin, client, discover, _):
        rows = discover()
        read = Mock(return_value={"available": 7})
        raw = json.dumps({"id": "inventory.lookup", "version": 1, "args": {"sku": "S1"}})

        def run(_):
            return Session().run("stable").execute(raw, rows, client, read)

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(run, range(4)))
        assert results == [{"available": 7}] * 4
        results[0]["available"] = -1
        assert run(None) == {"available": 7}
        with pytest.raises(ValueError):
            Session().run("stable").execute(raw.replace("S1", "S2"), rows, client, read)
        admin.grant("guest", "inventory.lookup", "invoke", False)
        with pytest.raises(ToolInvokeError):
            run(None)
        assert read.call_count == 1
