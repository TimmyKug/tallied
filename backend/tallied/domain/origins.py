"""Where a booking came from: a connection (bank, broker), an imported file, or neither.

A booking can have several origins: a bank sync finds one that a file brought before, or the
two accounts of a transfer are fed differently. Each raw record names its source; "manual"
means no import lists the booking (entered by hand, by an assistant or a recurring entry).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

# Sources that sync by themselves; every other import source is a file. "fints-camt" and
# "fints-mt940" are the family "fints".
CONNECTIONS = ("enablebanking", "fints", "traderepublic")


@dataclass(frozen=True)
class Origin:
    kind: str  # connection | file
    source: str  # family: fints, enablebanking, traderepublic, csv, camt, finanzguru, ...
    name: str | None  # the file's name, or the connection's
    at: datetime | None  # when Tallied first got it from there


def origin(source: str, filename: str | None = None, at: datetime | None = None) -> Origin:
    family = source.split("-", 1)[0]
    if family not in CONNECTIONS:
        return Origin("file", family, filename, at)
    # A sync is recorded as the connection, a space and its range of days.
    name = filename.rsplit(" ", 1)[0] if filename else None
    return Origin("connection", family, name, at)
