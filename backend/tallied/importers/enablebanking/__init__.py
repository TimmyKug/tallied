"""Bank sync through Enable Banking, a licensed PSD2 account-information service.

For banks without FinTS (e.g. Revolut). Tallied uses the user's own Enable Banking
application (free for linking one's own accounts) and only ever reads; see
:mod:`tallied.importers.enablebanking.guard`.
"""
