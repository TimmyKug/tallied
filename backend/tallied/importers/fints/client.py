"""python-fints' client, plus MT940 statements with the pending bookings kept apart."""

from __future__ import annotations

from datetime import date
from typing import Any

from fints.client import FinTS3PinTanClient
from fints.segments.statement import HKKAZ5, HKKAZ6, HKKAZ7


class TalliedFinTSClient(FinTS3PinTanClient):
    def get_transactions_mt940(self, account: Any, start: date, end: date | None = None) -> Any:
        """(booked, pending) MT940 texts. python-fints' own ``get_transactions`` leaves the
        pending ones out, or mixes them with the booked so they can't be told apart."""

        def split(responses: list[Any]) -> tuple[str, str]:
            # Some banks split the text anywhere, so the pages are joined before parsing.
            return (
                "".join((r.statement_booked or b"").decode("iso-8859-1") for r in responses),
                "".join((r.statement_pending or b"").decode("iso-8859-1") for r in responses),
            )

        with self._get_dialog() as dialog:
            command: Any = self._find_highest_supported_command(HKKAZ5, HKKAZ6, HKKAZ7)
            return self._fetch_with_touchdowns(
                dialog,
                lambda touchdown: command(
                    account=command._fields["account"].type.from_sepa_account(account),
                    all_accounts=False,
                    date_start=start,
                    date_end=end,
                    touchdown_point=touchdown,
                ),
                split,
                "HIKAZ",
            )
