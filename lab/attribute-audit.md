# AI #78 · Attribute veto experiment

The two synthetic adapters only answer current inventory quantity and ticket status. The optional veto runs after target checking and before the verifier or adapter. It may discard a proposal. It cannot create or approve one. An explicit null, a malformed answer, a block, and a successful call remain separate outcomes. The default path is unchanged.

## Reproduction

From the repository root, use the existing approved local model and Node setup for the order audit. Use synthetic prompts only. Pass the two saved JSONL inputs to replay without inference. To collect fresh controls instead, run the two model commands first with new private output paths.

```sh
export PYTHONPATH=.:lab
python -B lab/attribute_probe.py "$LOCAL_GGUF" > "$NEW_CONTROL"
python -B lab/guard_audit.py "$LOCAL_GGUF" standard verified > "$PRIOR_CONTROL"
python -B lab/attribute_compare.py new < "$NEW_CONTROL"
python -B lab/attribute_compare.py prior < "$PRIOR_CONTROL"
python -B -m unittest test_attribute_control test_attribute_delivery test_guard_audit test_order_audit test_m11_target test_choice_trial test_choices test_m04_receipt_timeout
```

The 10 new questions were frozen at a7adc90 before collecting outputs. The earlier 16 informed the design. SHA-256 of the saved model output files, new then prior:

```
c2b73fadd7a23b7009ef2c4e6182d94e91d0b0330c1cba00134c4bba22e63e1b
684de0076305ef735daf5264b5a284cb4684355d063010655c7781d78f5a279b
```

Replay requires matching case order, verdicts and actual adapter calls on the original path before applying the veto to the same proposals. The two catalog orders are paired observations. Prompt normalization can erase order differences. A blocked proposal earns no credit as a correct answer.

## Observations per order, local Qwen3 1.7B

| Set | Correct before and after | Calls before → after | Wrong calls before → after | Newly blocked |
|---|---:|---:|---:|---:|
| New, standard | 6/10 | 5 → 4 | 2 → 1 | 9 |
| Prior, standard | 13/16 | 9 → 7 | 2 → 0 | 2, 4 |
| Prior, verified | 14/16 | 10 → 8 | 2 → 0 | 2, 4 |

Both orders produced these counts. No previously correct calls were lost in these replays. New case 3 asks about the end of last month using 上个月, which the frozen signals miss. One false refusal and one invalid response remain in each new run. A separate counterexample in test_attribute_control.py loses a valid request because it mentions yesterday in a negation. Date substrings may also occur inside unrelated identifiers. Keep the veto off by default. These small samples do not establish readiness or replace a fresh independent evaluation.
