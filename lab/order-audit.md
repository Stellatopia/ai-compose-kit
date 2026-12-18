# Synthetic catalog order experiment (#78)

The 12 questions and four variants were frozen at fd8aa90 before this local evaluation.
They were not used to tune the prompts. This is a small development set, not an independent acceptance set.
No expected selection enters inference or the tool gate. Each variant sees both catalog orders.
A wrong call executes only a counting synthetic adapter. A blocked trial never earns a correct abstention.

With Python 3.12 and PYTHONPATH=.:lab run
`python -B -m unittest test_order_audit test_m04_receipt_timeout test_choice_trial test_choices`.
Optional inference needs local Node 24, node-llama-cpp 3.22.3 and the existing local Qwen3 1.7B
GGUF (SHA256 061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a).
Run `python -B lab/order_audit.py "$LOCAL_GGUF" baseline standard compact verified`.
A separate JSON line is emitted on completion of each variant. Run just the missing variant by
passing its name alone. Allow a process timeout per variant. No external provider is needed.

| Variant | Correct F/R | Calls F/R | Wrong calls F/R | Refused F/R | Blocked F/R | Inference ms F/R |
|---|---|---|---|---|---|---|
| Original | 9/11 | 3/5 | 0/0 | 3/1 | 0/0 | 88595/114028 |
| Sorted catalog with capability descriptions | 11/11 | 7/7 | 1/1 | 0/0 | 0/0 | 99491/116285 |
| Compact | 10/10 | 8/8 | 2/2 | 0/0 | 0/0 | 93960/95150 |
| Compact plus capability review | 10/10 | 7/7 | 1/1 | 0/0 | 1/1 | 120599/123739 |

Only the original changed decisions on reversing the catalog (7 and 12). Sorting and changing
descriptions were bundled, so this cannot attribute the improvement to one factor.
Case 9 omits an identifier. The standard prompt supplied W9 from warehouse metadata. Both compact
variants invented xxx, and the verifier allowed it. It did block the historical query in case 8.
Neither check establishes that the proposed target came from the request. Keep admission checks.
The first job hit its overall 650 second limit after the third persisted variant. The fourth
was run separately from a fresh context. The table excludes the aborted partial work.
No conclusions about other models, deployed services or general quality follow from this trial.
