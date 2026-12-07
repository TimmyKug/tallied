"""Hard read-only guarantee for FinTS: refuse to send anything but allowlisted segments.

Installed once per process by :func:`install`. It wraps ``fints.dialog.FinTSDialog.send``,
through which every business segment python-fints sends passes. Security envelopes
(HNHBK, HNSHK, HNVSK, …) are added below this point and are not checked here.
"""

from __future__ import annotations

import functools

#: Segment types Tallied may send. Everything here only reads data.
ALLOWED_SEGMENTS = frozenset(
    {
        # dialog management
        "HKIDN",  # identification
        "HKVVB",  # processing preparation (BPD/UPD versions)
        "HKSYN",  # synchronisation (system ID)
        "HKEND",  # end dialog
        "HKTAN",  # TAN process (strong customer authentication for the reads below)
        "HKTAB",  # list TAN media
        # reads
        "HKSPA",  # SEPA account list
        "HKSAL",  # balance
        "HKKAZ",  # statement, MT940
        "HKCAZ",  # statement, camt.052
        "HKWPD",  # securities holdings
        "DKKKU",  # credit card statement (bank-specific)
    }
)

#: Examples of what must never be sent (used by the tests): transfers, direct debits,
#: standing orders, instant payments, payee verification for transfers.
FORBIDDEN_EXAMPLES = ("HKCCS", "HKCCM", "HKIPZ", "HKDSE", "HKDME", "HKCDE", "HKCSE", "HKVPP")


class ForbiddenSegmentError(RuntimeError):
    """Raised instead of sending a non-read-only FinTS segment."""


def segment_type(segment: object) -> str:
    header = getattr(segment, "header", None)
    return str(getattr(header, "type", "") or type(segment).__name__[:5])


def check(segments) -> None:
    for s in segments:
        t = segment_type(s)
        if t not in ALLOWED_SEGMENTS:
            raise ForbiddenSegmentError(f"Tallied is read-only: refusing to send FinTS segment {t}")


def install() -> None:
    from fints.dialog import FinTSDialog

    if getattr(FinTSDialog.send, "_tallied_guard", False):
        return
    original = FinTSDialog.send

    @functools.wraps(original)
    def guarded_send(self, *segments, **kwargs):
        check(segments)
        return original(self, *segments, **kwargs)

    guarded_send._tallied_guard = True  # type: ignore[attr-defined]
    FinTSDialog.send = guarded_send  # type: ignore[method-assign]
