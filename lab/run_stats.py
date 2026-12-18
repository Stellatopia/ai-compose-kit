"""Monotonic, local timings. Never pass user text, credentials or argument values here."""

from contextvars import ContextVar
from time import monotonic

_current = ContextVar("inference_stats", default=None)


def ms(start):
    return round(1000 * (monotonic() - start))


def mark(name, start):
    row = _current.get()
    if row is not None:
        row[name] = ms(start)


def measured(row, model, *args, **kwargs):
    row.update(queue_ms=None, checksum_ms=None, process_ms=None, first_ms=None)
    token = _current.set(row)
    start = monotonic()
    try:
        answer, first = model(*args, **kwargs)
        row["first_ms"] = first
        return answer
    finally:
        row["model_ms"] = ms(start)
        _current.reset(token)


class ObservedClient:
    """The underlying client remains the only authorization authority."""

    def __init__(self, client, receipt):
        self.client = client
        self.receipt = receipt
        self.elapsed = 0
        receipt.update(authorization_checks=0, authorization_ms=0, denials=0)

    def __getattr__(self, name):
        return getattr(self.client, name)

    def authorize(self, tool, version):
        start = monotonic()
        allowed = False
        try:
            allowed = self.client.authorize(tool, version)
            return allowed
        finally:
            self.elapsed += monotonic() - start
            self.receipt["authorization_checks"] += 1
            self.receipt["authorization_ms"] = round(1000 * self.elapsed)
            if not allowed:
                self.receipt["denials"] += 1
