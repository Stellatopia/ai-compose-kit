# Local Buddy application

This opt-in application exercises #13, #16, #42, #43, #77 and #78. It runs with synthetic data, one trusted local owner, and a real loopback Registry. Its three components are a local model adapter, a host enforcing the manifest, scope and permission checks, and two read-only lookup implementations. A separate owner command seeds local data. No external writes, credentials for remote systems or changes to the default runtime are required.

## Run

Use Python 3.12 with this package installed or on PYTHONPATH, Node 24 with node-llama-cpp 3.22.3 on the module path, and Qwen3-1.7B-Q8_0.gguf from Qwen/Qwen3-1.7B-GGUF. The adapter checks its SHA-256. The existing application can inject another model callback at the Python boundary. Start the Registry described in the Domain Bricks local application guide. The token file contains a reader capability. Use only synthetic data and a private directory.

```bash
export PYTHONPATH=.:lab
buddy() {
    python3 -B lab/desk.py --home "$HOME/desk-local" --model "$GGUF" --port 17891 --token "$REGISTRY/reader.token" "$@"
}
buddy set inventory K38 29
buddy set ticket P72 assigned
buddy --run first ask '请查物料 K38 的当前可用库存。'
buddy trace first
buddy ask '请查工单 P72 的当前状态。'
buddy ask '明天会下雨吗？'
```

A lookup accepts one uppercase letter and 1–8 digits. An unavailable value, refusal, invalid model output, and a tool returning data have distinct statuses. Use a new run ID for a new request. A repeated ID either returns its still-visible result or a refusal. An interrupted pending execution never restarts silently. The receipt omits raw prompts and result values. The private database includes records, request fingerprints and pointers, so it must remain local. Timing includes subprocess startup. The first-token interval is measured inside generation. Unknown provider cost and token usage are null.

With both the Lore Library repository root and its lab directory on PYTHONPATH and its API on port 17892, add `--library UUID` to ask about exact original lines such as `K38 allocation 31` or `P72 progress investigating`. A revision change or withdrawn citation can invalidate a receipt. Conflicting values in the retrieved evidence block the read. A finite search cannot establish global uniqueness. This path is for plain verified records, not extracted documents.

## Paged reads

```bash
buddy lot W9 K32 L1 10
buddy lot W9 K32 L2 20
buddy lot W9 K32 L3 30
buddy --run pages --limit 4 stock W9 K32 25
buddy trace pages
```

Use the currently authorized warehouse, initially W9. Each lot has an ID and a nonnegative quantity. The command looks for the first lot in lexicographic ID order meeting the minimum. The optional final SKU allows an alternate only on exhaustion. The model sees a fixed capability description and one result category. Only the host supplies arguments and follows opaque cursors. The local page limit is two. The example expects START, SHRINK, NEXT, then L3. Each call is checked against the current definition and grant. The page reader keeps a separate execution ledger. A budget stop is an incomplete outcome. Query with another run ID after a data change. The paging implementation reuses the inventory capability and adds host-owned pagination, without changing the public schema.

## Verification

Run `python3 -B -m pytest -q lab/test_desk.py` with the test dependencies. This exercises injected choices and durable storage. Run the commands above separately to check real inference. The seven scenario runner in registry_replay.py uses a synthetic permission store, separate from the persistent application. Native configuration import remains separate from executing a harness. No runtime migration or production approval is implied.

## Scope and date checks

The owner set command uses the currently authorized inventory warehouse or ticket queue from the service. The scope is part of the key for reads, writes, and replay. Database rows from older unscoped prototypes are preserved separately and cannot be served as scoped facts. Re-enter such synthetic rows explicitly in the intended warehouse or queue. The library reader uses a specified library as a separate source of truth with current applicability in UTC+08, including on replay. A library must contain data for a single intended domain. The host does not infer a warehouse from an unqualified text line. Install the matching Lore Library root and lab on the Python path for the dated reader.

### Binding knowledge to a tool

Before an original-line lookup the trusted owner must declare its business scope explicitly. For the initial definitions and a library identified by LIB:

```bash
buddy --library "$LIB" bind inventory W9
buddy --library "$LIB" bind ticket Q4
buddy --library "$LIB" ask '请查物料 K38 的当前可用库存。'
```

Binding records a local owner assertion about an ID, not a content or existence check. A binding requires current invocation permission and the expected warehouse or queue. It cannot be changed to another scope. Reads and replays recheck the current grant and compare scope before contacting the library. Use a separate library for a different scope. Earlier libraries require the same explicit binding. Keep the private client state. Model calls sharing one local file are serialized using an advisory lock with a finite wait on Linux.

A missing or mismatched library binding is rejected before starting the adapter. Such a rejection records zero calls. An authorization change during a started action can still invalidate the result.

### Reading local timings

Trace shows model queue wait, GGUF checksum time and inference process duration separately. first_ms starts at generation inside that process, not when queuing. model_ms includes all three phases. authorization_ms for a run sums the authorization RPC durations; this can overlap the adapter read. Do not add it to model and tool time. The single-read adapter time does not include the separate result recheck. Multi-step receipts include parent, attempt, prior feedback, action and monotonic offsets from the same host clock. The gap is measured from the previous read end. Proposed counts validated proposals. Calls counts adapter starts on a single read or recorded page reads during paging. Neither raw model text nor argument values are exported. Use non-sensitive run identifiers. Cost and usage are unknown.
