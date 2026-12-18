"""Correction clause recognition for the temporal scope decision (AI #78).

solve(question) normalizes ``question``: only ASCII is lowercased and ASCII
whitespace plus the ideographic space U+3000 are removed. It then recognizes
the single narrow correction the decision may strip: the text after the final
full-width or ASCII comma up to one optional terminator (CJK or ASCII
question and exclamation marks, the CJK full stop or an ASCII period) must
be exactly 不是, 不查 or 不要查 followed by exactly 昨天, 昨日, 上周, 上月 or
上个月 and an optional 的, while the text before the comma holds one of
今天, 现在, 当前, 目前 and one of 库存, 余量, 数量. Returns
``(considered, stripped)``: the normalized question without that clause when
``stripped`` is True, otherwise the whole normalized question. There is no
English correction syntax. Pure: no imports, no I/O, no mutation.
"""

_CURRENT = ("今天", "现在", "当前", "目前")
_STOCK = ("库存", "余量", "数量")
_CORRECTIONS = frozenset(
    verb + day + tail
    for verb in ("不是", "不查", "不要查")
    for day in ("昨天", "昨日", "上周", "上月", "上个月")
    for tail in ("", "的")
)
_TERMINATORS = "\u3002\uff1f\uff01\u003f\u0021\u002e"
# A-Z lowercased; ASCII whitespace (U+0009..U+000D, U+0020) and U+3000 removed.
_NORMALIZE = {code: code + 32 for code in range(65, 91)}
_NORMALIZE.update({code: None for code in (9, 10, 11, 12, 13, 32, 0x3000)})


def _mentions(text, words):
    """Return True when ``text`` contains any of ``words``."""
    return any(word in text for word in words)


def solve(question):
    """Return ``(considered, stripped)`` for the normalized ``question``."""
    text = question.translate(_NORMALIZE)
    comma = max(text.rfind("\uff0c"), text.rfind(","))
    if comma < 0:
        return text, False
    suffix = text[comma + 1 :]
    if suffix and suffix[-1] in _TERMINATORS:
        suffix = suffix[:-1]
    prefix = text[:comma]
    if suffix not in _CORRECTIONS or not _mentions(prefix, _CURRENT) or not _mentions(prefix, _STOCK):
        return text, False
    return prefix, True
