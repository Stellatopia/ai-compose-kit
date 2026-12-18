"""Decision boundary for an untrusted, decoded authorization reply.

The reply is data only: nothing in it is executed, interpreted or logged.
"""


def solve(x):
    """Classify one decoded authorization response.

    x is the host-decoded reply: None for any non-object root, or an ordered
    list of [key, value] members in which duplicates and escaped-equivalent
    names remain separate entries.

    Returns 'permitted' for exactly one member ['allowed', true] and 'denied'
    for exactly one member ['allowed', false]. Anything else is 'invalid': a
    repeated allowed member even with equal values, extra properties, any
    other or non-string key, and non-boolean values such as 1, 0 or 'true'.
    The input is never modified.
    """
    if not isinstance(x, list) or len(x) != 1:
        return "invalid"
    member = x[0]
    if not isinstance(member, list) or len(member) != 2:
        return "invalid"
    key, value = member
    if key != "allowed":
        return "invalid"
    if value is True:
        return "permitted"
    if value is False:
        return "denied"
    return "invalid"
