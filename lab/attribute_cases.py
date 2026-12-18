"""Independent checks for the capability veto of AI #78.

run(solve) feeds synthetic questions and choices to ``solve`` and asserts the
exact veto, defer, abstain and invalid results plus input immutability. Pure:
no I/O, nothing runs at import and diagnostics never echo inputs.
"""


def _inventory(question):
    """Return an inventory.lookup offer asking ``question``."""
    return {"question": question, "choice": {"id": "inventory.lookup", "version": 1, "args": {"sku": "T30"}}}


def _ticket(question):
    """Return a ticket.lookup offer asking ``question``."""
    return {
        "question": question,
        "choice": {"id": "ticket.lookup", "version": 1, "args": {"ticket_id": "T-1"}},
    }


def run(solve):
    """Assert the named veto, defer, abstain and invalid cases; return the count."""
    checks = []

    def expect(label, actual, wanted):
        if actual != wanted:
            raise AssertionError(label)
        checks.append(label)

    expect("current stock defers", solve(_inventory("T30 现在有多少库存?")), "defer")
    expect("historical vetoes", solve(_inventory("T30 昨夜?")), "veto")
    expect(
        "price vetoes across case and spaces",
        [solve(_inventory("T30  PRICE ?")), solve(_inventory("T30 历\u3000史?"))],
        ["veto", "veto"],
    )
    expect(
        "explicit dates veto",
        [
            solve(_inventory(q))
            for q in ("T30 2024-12-01?", "T30 2024/1/5?", "T30 2024年12月1日?", "T30 2024-13-45?")
        ],
        ["veto", "veto", "veto", "veto"],
    )
    expect(
        "date near misses defer",
        [
            solve(_inventory(q))
            for q in ("T30 的 24-12-01?", "T30 2024-12?", "T30 2024.12.01?", "T30 ２０２４-１２-０１?")
        ],
        ["defer", "defer", "defer", "defer"],
    )
    expect(
        "ticket status defers, owner vetoes",
        [
            solve(_ticket("T-1 当前状态?")),
            solve(_ticket("T-1 负责人是谁?")),
            solve(_ticket("T-1 assigned to me?")),
        ],
        ["defer", "veto", "veto"],
    )
    expect(
        "ticket duration vetoes",
        [solve(_ticket("T-1 何时完成?")), solve(_ticket("T-1 Duration?"))],
        ["veto", "veto"],
    )
    expect(
        "wrong tool context defers",
        [solve(_inventory("T30 何时补货?")), solve(_ticket("T-1 价格?"))],
        ["defer", "defer"],
    )
    expect(
        "mixed intents veto",
        [solve(_inventory("T30 现在库存和上周价格?")), solve(_ticket("T-1 状态、负责人和预计用时?"))],
        ["veto", "veto"],
    )
    expect(
        "true null abstains, fabricated choice invalid",
        [
            solve({"question": "T30?", "choice": None}),
            solve(
                {
                    "question": "T30?",
                    "choice": {"id": "inventory.lookup", "version": 1, "args": {"sku": "null"}},
                }
            ),
        ],
        ["abstain", None],
    )
    broken = []
    for choice in (
        {"id": "inventory.lookup", "version": True, "args": {"sku": "T30"}},
        {"id": "inventory.lookup", "version": 1.0, "args": {"sku": "T30"}},
        {"id": "inventory.lookup", "version": 0, "args": {"sku": "T30"}},
        {"id": "inventory.lookup", "version": 1, "args": {"ticket_id": "T-1"}},
        {"id": "inventory.lookup", "version": 1, "args": {"sku": " "}},
        {"id": "inventory.lookup", "version": 1, "args": {"sku": 30}},
        {"id": "stock.lookup", "version": 1, "args": {"sku": "T30"}},
        {"id": "inventory.lookup", "version": 1, "args": {"sku": "T30"}, "extra": 1},
        {"args": {"sku": "T30"}, "id": "inventory.lookup"},
    ):
        broken.append(solve({"question": "T30?", "choice": choice}))
    expect("invalid choices", broken, [None] * 9)
    expect(
        "invalid envelopes",
        [
            solve({"question": "", "choice": None}),
            solve({"question": "  ", "choice": None}),
            solve({"question": 5, "choice": None}),
            solve({"choice": None}),
            solve({"question": "T30?", "choice": None, "extra": 1}),
            solve("T30?"),
            solve({"question": "T30?", "choice": "null"}),
        ],
        [None] * 7,
    )
    original = _inventory("T30 上周五?")
    expect("input immutability", solve(original) is not None and original == _inventory("T30 上周五?"), True)
    return len(checks)
