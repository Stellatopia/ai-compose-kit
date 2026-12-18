"""Buddy CLI: explicit trusted discovery, local inference, bounded reads, durable receipts."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from buddy import Session, VisibleResult
from choice_trial import CAPABILITIES, _domains, _grounded, capability_denial, prompt
from client import Client
from run_stats import ObservedClient, measured, ms
from run_stats import mark as record_time
from s01 import CONTRACTS, discover, selection
from s02 import ToolInvokeError, event_ids

TYPES = ("inventory", "ticket")
IDENT = re.compile("[A-Z][0-9]{1,8}")
PIN = "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def candidates(client):
    manifest = json.dumps(
        {
            "schema_version": 1,
            "tools": [{"id": i, "name": desc} for i, desc in CAPABILITIES.items()],
            "skills": [{"id": "skill.inspect", "requires": list(CAPABILITIES), "uses": []}],
        }
    ).encode()
    result = []
    for kind in TYPES:
        eligible = discover(client, kind, manifest, ["skill.inspect"])
        for t in client.list_tools(kind)["items"]:
            if {"id": t["id"], "version": t["version"]} in eligible and t["id"] == kind + ".lookup":
                result.append(t)
    return result


def infer(model, message, *, pages=False):
    """Never inherit caller credentials in the node process."""
    # Serialize CPU inference per local GGUF, including Lore and other processes.
    with model.open("rb") as f:
        enqueued = monotonic()
        deadline = enqueued + 180
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= deadline:
                    record_time("queue_ms", enqueued)
                    raise ToolInvokeError("MODEL_BUSY") from None
                sleep(0.1)
        record_time("queue_ms", enqueued)
        check = monotonic()
        fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
        record_time("checksum_ms", check)
        if fingerprint != PIN:
            raise ValueError("model checksum")
        start = monotonic()
        try:
            return _generate(model, message, pages)
        finally:
            record_time("process_ms", start)


def _generate(model, message, pages):
    out = subprocess.run(
        ["node", str(Path(__file__).with_name("pages.mjs" if pages else "choice.mjs")), str(model.resolve())],
        input=json.dumps({"prompt": message}) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=120,
        env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]},
    )
    items = [json.loads(line) for line in out.stdout.splitlines()]
    if not items[0].get("ready"):
        raise RuntimeError("model not ready")
    return items[-1]["raw"], items[-1]["first"]


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS bindings(library TEXT, kind TEXT, scope TEXT NOT NULL, PRIMARY KEY(library,kind));
    CREATE TABLE IF NOT EXISTS scoped_data(kind TEXT, scope TEXT, code TEXT, value TEXT, revision INTEGER,
            PRIMARY KEY(kind,scope,code));
    CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, fingerprint TEXT, receipt TEXT, pointer TEXT,
      created TEXT DEFAULT CURRENT_TIMESTAMP);
    """)


def location(client, kind, version=None):
    tool = kind + ".lookup"
    items = [t for t in client.list_tools(kind)["items"] if t["id"] == tool]
    if len(items) != 1:
        raise ToolInvokeError("TOOL_DENIED")
    current = items[0]
    if version is not None and version != current["version"]:
        raise ToolInvokeError("BAD_VERSION")
    label = "warehouse" if kind == "inventory" else "queue"
    scope = current["attributes"][label]
    if not IDENT.fullmatch(scope) or not client.authorize(tool, current["version"]):
        raise ToolInvokeError("TOOL_DENIED")
    return scope


def binding(db, library, kind, scope):
    row = db.execute("SELECT scope FROM bindings WHERE library=? AND kind=?", (library, kind)).fetchone()
    if not row:
        raise ToolInvokeError("LIBRARY_UNBOUND")
    if row[0] != scope:
        raise ToolInvokeError("SCOPE_MISMATCH")


def bind(db, library, kind, expected, client):
    if not library or kind not in TYPES or location(client, kind) != expected:
        raise ToolInvokeError("SCOPE_MISMATCH")
    with db:
        db.execute("INSERT OR IGNORE INTO bindings VALUES (?,?,?)", (library, kind, expected))
        binding(db, library, kind, expected)
    return {"library": library, "kind": kind, "scope": expected}


def put(db, kind, code, value, *, scope=None):
    if scope is None:
        scope = {"inventory": "W9", "ticket": "Q4"}.get(kind)
    if not scope or not IDENT.fullmatch(scope):
        raise ValueError("invalid scope")
    if kind not in TYPES or not IDENT.fullmatch(code) or not 0 < len(value.strip()) <= 128:
        raise ValueError("invalid record")
    if kind == "inventory":
        if not re.fullmatch(r"[0-9]{1,12}", value):
            raise ValueError("nonnegative amount required")
        value = int(value)
    with db:
        db.execute(
            "INSERT INTO scoped_data VALUES (?,?,?,?,1) ON CONFLICT(kind,scope,code) DO UPDATE SET "
            "value=excluded.value, revision=revision+1",
            (kind, scope, code, json.dumps(value)),
        )
    return {"saved": code, "kind": kind, "scope": scope}


def local(db, kind, code, scope):
    row = db.execute(
        "SELECT value,revision FROM scoped_data WHERE kind=? AND scope=? AND code=?", (kind, scope, code)
    ).fetchone()
    return {"value": json.loads(row[0]) if row else None, "revision": row[1] if row else None, "scope": scope}


def source(port, library, kind, code, pointer=None):
    from current_evidence import dated
    from query import fetch, query

    req = dated(fetch(port))
    tag = "allocation" if kind == "inventory" else "progress"
    prefix = f"{code} {tag} "
    root = f"/v1/libraries/{library}"
    initial = req(root + "/wiki/lifecycle")
    values = set()

    def collect(text):
        if text.startswith(prefix):
            values.add(text[len(prefix) :].strip())
        return False

    query(req, library, code, collect)
    if len(values) > 1:
        raise ToolInvokeError("CONFLICTING_SOURCES")
    if not values:
        raise ToolInvokeError("NO_VERIFIED_SOURCE")
    if pointer is None:
        hit = query(req, library, code, lambda line: line.startswith(prefix))
        if not hit["reference"]:
            raise ToolInvokeError("NO_VERIFIED_SOURCE")
        ref = hit["reference"]
    else:
        ref = pointer["reference"]
    if ref.get("filename", "").startswith("doc-"):
        raise ToolInvokeError("USE_ORIGINAL_DOCUMENT_READER")
    if ref["library_id"] != library:
        raise ToolInvokeError("RESULT_DENIED")
    fields = {k: ref[k] for k in ["source_id", "version", "content_sha256", "start_line", "end_line"]}
    r = req(f"/v1/libraries/{library}/sources/resolve", {"source_ref": fields})
    if (
        r.get("status") != "resolved"
        or r.get("content_hash_verified") is not True
        or any(r.get(k) != v for k, v in ref.items())
        or not r["text"].startswith(prefix)
    ):
        raise ToolInvokeError("RESULT_DENIED")
    value = r["text"][len(prefix) :].strip()
    if value not in values or initial != req(root + "/wiki/lifecycle"):
        raise ToolInvokeError("RESULT_DENIED")
    if not value or len(value) > 128 or (kind == "inventory" and not re.fullmatch("[0-9]{1,12}", value)):
        raise ToolInvokeError("BAD_SOURCE")
    return {
        "value": int(value) if kind == "inventory" else value,
        "reference": ref,
        "revision": initial["knowledge_revision"],
    }


def lookup(db, options, tool, code, client, version, pointer=None):
    kind = CONTRACTS[tool][0]
    scope = location(client, kind, version)
    if options.library:
        binding(db, options.library, kind, scope)
        from query import QueryError

        try:
            return source(options.lore_port, options.library, kind, code, pointer)
        except QueryError as exc:
            raise ToolInvokeError(exc.kind.upper().replace("-", "_")) from None
    return local(db, kind, code, scope)


def resume(db, options, client, receipt, pointer):
    if receipt["status"] == "pending":
        raise ToolInvokeError("INCOMPLETE_RUN")
    if not pointer:
        return {**receipt, "replayed": True}
    t = receipt["tool"]
    if not client.authorize(t["id"], t["version"]):
        raise ToolInvokeError("TOOL_DENIED")
    result = lookup(db, options, t["id"], pointer["code"], client, t["version"], pointer)
    if digest(result) != pointer["hash"] or not client.authorize(t["id"], t["version"]):
        raise ToolInvokeError("RESULT_DENIED")
    return {**receipt, "replayed": True, "result": result}


def ask(db, opts, client, question, model_call=infer):
    rid = opts.run or uuid4().hex
    event_ids(rid, "lookup")
    if not 0 < len(question.strip()) <= 512 or "<|" in question:
        raise ValueError("question length")
    fp = digest([client.port, client.capability, opts.library, opts.lore_port, question])
    receipt = {
        "run": rid,
        "status": "pending",
        "calls": 0,
        "model": "Qwen3-1.7B-Q8_0",
        "usage": None,
        "cost": None,
    }
    with db:
        created = db.execute(
            "INSERT OR IGNORE INTO runs(id,fingerprint,receipt) VALUES (?,?,?)",
            (rid, fp, json.dumps(receipt)),
        ).rowcount
    if not created:
        prior, raw, p = db.execute(
            "SELECT fingerprint,receipt,pointer FROM runs WHERE id=?", (rid,)
        ).fetchone()
        if prior != fp:
            raise ToolInvokeError("RUN_CONFLICT")
        return resume(db, opts, client, json.loads(raw), json.loads(p) if p else None)
    start = monotonic()
    pointer = None
    result = None
    client = ObservedClient(client, receipt)
    receipt.update(proposed=0, adapter_ms=None, adapter_started_ms=None)
    run = Session().run(rid)
    try:
        tools = candidates(client)
        rows = [{"id": t["id"], "version": t["version"]} for t in tools]
        receipt["candidates"] = rows
        if not tools:
            raise ToolInvokeError("NO_AUTHORIZED_TOOLS")
        mark = monotonic()
        message = prompt(question, tools, preserve_order=True).replace("<|", "< |")
        receipt.update(model_started_ms=round((mark - start) * 1000), prompt_bytes=len(message.encode()))
        raw = measured(receipt, model_call, opts.model, message)
        mark = monotonic()
        chosen = selection(raw, rows)
        receipt["validation_ms"] = round((monotonic() - mark) * 1000)
        if not chosen:
            receipt["status"] = "abstain" if raw.strip(" \r\n\t") == "null" else "invalid_selection"
            run.execute(raw, rows, client)
        else:
            tool = chosen["id"]
            receipt.update(proposed=1, proposed_tool=tool, argument_names=sorted(chosen["args"]))
            if not _grounded(question, chosen) or tool not in _domains(question):
                raise ToolInvokeError("UNGROUNDED")
            reason = capability_denial(question, chosen)
            if reason:
                raise ToolInvokeError(reason)
            code = chosen["args"][CONTRACTS[tool][1]]
            receipt["tool"] = {"id": tool, "version": chosen["version"]}

            if opts.library:
                # A known denial must not start an adapter action. Recheck in
                # lookup as well in case the catalog changes while dispatching.
                kind = CONTRACTS[tool][0]
                binding(db, opts.library, kind, location(client, kind, chosen["version"]))

            def read(name, version, args):
                receipt["adapter_started_ms"] = ms(start)
                began = monotonic()
                try:
                    data = lookup(db, opts, name, code, client, version)
                finally:
                    receipt["adapter_ms"] = ms(began)

                def check(value):
                    return (
                        client.authorize(name, version)
                        and lookup(db, opts, name, code, client, version, value) == value
                    )

                return VisibleResult(data, check)

            result = run.execute(raw, rows, client, read)
            pointer = {"code": code, "hash": digest(result)}
            if "reference" in result:
                pointer["reference"] = result["reference"]
            receipt["status"] = "found" if result["value"] is not None else "empty"
    except ToolInvokeError as e:
        receipt.update(status="blocked", error=e.code)
    except Exception as e:  # noqa: BLE001 - isolate adapter failures and expose only their category
        receipt.update(status="failed", error=type(e).__name__)
    evidence = run.receipt()
    receipt.update(
        calls=evidence["executions"],
        events=evidence["events"],
        elapsed_ms=round((monotonic() - start) * 1000),
    )
    with db:
        db.execute(
            "UPDATE runs SET receipt=?,pointer=? WHERE id=?",
            (json.dumps(receipt), json.dumps(pointer) if pointer else None, rid),
        )
    return {**receipt, "result": result}


def main(a):
    if a.library:
        from uuid import UUID

        a.library = str(UUID(a.library))
    a.home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if a.home.is_symlink() or a.home.stat().st_mode & 0o077:
        raise ValueError("private home required")
    with sqlite3.connect(a.home / "buddy.sqlite") as db:
        init(db)
        match a.command:
            case ["bind", kind, expected]:
                return bind(db, a.library, kind, expected, Client(a.port, a.token.read_text().strip()))
            case ["set", kind, code, value]:
                if a.library or kind not in TYPES:
                    raise ValueError("local data only")
                client = Client(a.port, a.token.read_text().strip())
                return put(db, kind, code, value, scope=location(client, kind))
            case ["trace", rid]:
                row = db.execute("SELECT receipt FROM runs WHERE id=?", (rid,)).fetchone()
                if not row:
                    raise ValueError("unknown run")
                return json.loads(row[0])
            case ["lot", region, sku, lot, n]:
                from lot_reader import put as save

                return save(db, region, sku, lot, n)
            case ["stock", region, sku, minimum, *other]:
                from lot_reader import run as scan

                return scan(
                    db,
                    a,
                    Client(a.port, a.token.read_text().strip()),
                    region,
                    sku,
                    minimum,
                    other,
                    infer,
                    candidates,
                    digest,
                )
            case ["ask", question]:
                if not a.token or not a.model:
                    raise ValueError("token and model required")
                return ask(db, a, Client(a.port, a.token.read_text().strip()), question)
            case _:
                raise ValueError(
                    "bind KIND SCOPE, set, trace, ask, lot REGION SKU LOT QTY, stock REGION SKU MIN [ALTERNATE]"
                )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--token", type=Path)
    p.add_argument("--model", type=Path)
    p.add_argument("--port", type=int, default=17891)
    p.add_argument("--lore-port", type=int, default=17892)
    p.add_argument("--library")
    p.add_argument("--run")
    p.add_argument("--limit", type=int, default=2)
    p.add_argument("--budget", type=int, default=6)
    p.add_argument("command", nargs="+")
    try:
        output = main(p.parse_args())
    except Exception as error:  # noqa: BLE001 - isolate adapter failures and expose only their category
        output = {
            "status": "failed",
            "error": error.code if isinstance(error, ToolInvokeError) else type(error).__name__,
        }
    print(json.dumps(output, ensure_ascii=False))
    sys.exit(int(output.get("status") in ("failed", "blocked", "invalid_selection")))
