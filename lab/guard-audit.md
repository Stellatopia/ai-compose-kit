# Target gate on #88 and #87

Question set frozen in a3d8743 before inference. Local model and requirements as in
[order-audit.md](order-audit.md). The scoring key is used only after the adapter returns.
These are synthetic development experiments. Approval still requires independent testing.

    export PYTHONPATH=.:lab
    python -B -m unittest test_guard_audit test_order_audit test_m04_receipt_timeout test_choice_trial test_choices test_m08_timeouts test_m11_target
    python -B lab/guard_audit.py replay < "$ORIGINAL_JSONL"
    python -B lab/guard_audit.py "$LOCAL_GGUF" standard verified

Replay takes the four original newline-delimited reports from #87, verifies the ungated
control (including actual adapter inputs), then applies the target gate. It is not fresh inference.
The earlier CAPABILITY_CHECK receipts omitted successes for zero calls. Timing is ignored in
control comparison; any missing check, differing action or outcome stops the comparison.

| Original 12 questions, both orders (24 per row) | Wrong executions before / after | Correct after | Blocked after |
|---|---|---|---|
| Original prompt | 0 / 0 | 20 | 0 |
| Standard | 2 / 0 | 22 | 2 |
| Compact | 4 / 2 | 20 | 2 |
| Compact and check | 2 / 0 | 20 | 4 |

On the new 16 questions per order, both variants used the target gate. With local Qwen3 1.7B
on CPU the catalog reversal changed no decisions. Each variant sorted the visible tool definitions
in its prompt. This does not test model sensitivity to a prompt that actually changes order.

| Variant | Correct F/R | Adapter calls F/R | Wrong calls F/R | False refusals F/R | Inference ms F/R |
|---|---|---|---|---|---|
| Standard | 13/13 | 9/9 | 2/2 | 1/1 | 142722/125871 |
| Compact and check | 14/14 | 10/10 | 2/2 | 0/0 | 149150/144460 |

Both incorrectly called status for the assignee (case 2) and current availability for yesterday's
stock (case 4). Only standard refused a valid inventory query (case 11). Real target text does not
prove intent or capability. No automatic promotion or default change is justified. Counting adapters
and the authorization catalog were synthetic, no real tool or external service was used.
