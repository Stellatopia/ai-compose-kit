"""Host state behind a waiting paging scenario (AI #77).

solve(scenario) replays the prior turns of a scenario that
``page_session.solve`` reported ``waiting`` exactly as the session did,
through ``page_transition.start`` and ``next_state``: the region is never
touched, the sku only moves from the primary to the alternate the host
consented to, the limit shrinks from the original one and resets to it on
alternate, and each ``more`` cursor is kept as the opaque host cursor while
the repeat history refuses a cursor offered twice for the same sku. Returns
the arguments the host expects next, ``{sku, limit, cursor, expected}``.
Pure: no I/O, the scenario is never modified.
"""

from page_transition import next_state, start


def solve(scenario):
    """Return the host arguments expected after the prior turns of ``scenario``."""
    origin = scenario["limit"]
    alternate = scenario["alternate"]
    state = start(scenario["primary"], origin)
    offered = {}
    for _, _, feedback, cursor in scenario["turns"]:
        state = next_state(state, feedback, cursor, alternate, origin, offered)[1]
    return state
