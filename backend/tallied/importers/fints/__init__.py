"""FinTS (HBCI) bank access, read-only.

Tallied only ever *reads* from banks: account lists, balances, statements, holdings. The
guard in :mod:`.guard` makes that a hard guarantee by refusing to send any FinTS segment that
is not on an allowlist of read-only business transactions, so no code path (ours or a bug in a
dependency) can initiate a payment.
"""
