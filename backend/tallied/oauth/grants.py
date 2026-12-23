"""Codes and tokens for approved assistants. Only hashes are stored."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from tallied import audit
from tallied.db.models import OAuthCode, OAuthGrant, OAuthToken, User
from tallied.security import SCOPES, hash_token, new_token

# What an assistant can be given. Never offered: write:transactions, as:owner, admin.
OFFERED = (
    "read",
    "write:annotations",
    "write:rules",
    "write:subscriptions",
    "write:budgets",
    "sync:banks",
)
assert set(OFFERED) < set(SCOPES)

CODE_TTL = timedelta(seconds=60)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
# A client whose response got lost may repeat a refresh this long after it was used.
REUSE_GRACE = timedelta(seconds=30)

_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")


class TokenError(Exception):
    """An OAuth error response of the token endpoint."""

    def __init__(self, error: str, description: str):
        super().__init__(description)
        self.error, self.description = error, description


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str
    scopes: list[str]


@dataclass(frozen=True)
class Identity:
    """Who a request to /mcp acts for. Plain data: it crosses threads and sessions."""

    grant_id: int
    user_id: int
    actor: str
    scopes: frozenset[str]


def actor_name(grant: OAuthGrant) -> str:
    return f"token:{grant.client_name[:50]}"  # fits the audit log's column


def valid_challenge(challenge: str) -> bool:
    return bool(_CHALLENGE.fullmatch(challenge))


def new_code(
    db: Session,
    *,
    user_id: int,
    client_id: str,
    client_name: str,
    redirect_uri: str,
    scopes: list[str],
    resource: str,
    challenge: str,
) -> str:
    now = datetime.now(UTC)
    # Used codes are kept for a day, to notice when one is presented again.
    db.execute(delete(OAuthCode).where(OAuthCode.expires_at < now - timedelta(days=1)))
    code = new_token("toc")
    db.add(
        OAuthCode(
            user_id=user_id,
            code_hash=hash_token(code),
            client_id=client_id,
            client_name=client_name,
            redirect_uri=redirect_uri,
            scopes=scopes,
            resource=resource,
            challenge=challenge,
            expires_at=now + CODE_TTL,
        )
    )
    return code


def _issue(db: Session, grant: OAuthGrant, now: datetime) -> Tokens:
    access, refresh = new_token("toa"), new_token("tor")
    for kind, token, ttl in (("access", access, ACCESS_TTL), ("refresh", refresh, REFRESH_TTL)):
        db.add(
            OAuthToken(
                grant_id=grant.id, kind=kind, token_hash=hash_token(token), expires_at=now + ttl
            )
        )
    return Tokens(access, refresh, list(grant.scopes))


def end_grant(db: Session, grant: OAuthGrant, *, actor: str, reason: str | None = None) -> None:
    audit.record(
        db,
        user_id=grant.user_id,
        actor=actor,
        action="delete",
        object_type="assistant",
        object_id=grant.id,
        before={"name": grant.client_name, **({"reason": reason} if reason else {})},
    )
    db.delete(grant)


def end_all(db: Session, user_id: int) -> None:
    """Disconnect all of a user's assistants, pending approvals included (new password)."""
    db.execute(delete(OAuthCode).where(OAuthCode.user_id == user_id))
    db.execute(delete(OAuthGrant).where(OAuthGrant.user_id == user_id))


def exchange_code(
    db: Session, *, code: str, client_id: str, redirect_uri: str, verifier: str, resource: str
) -> Tokens:
    now = datetime.now(UTC)
    invalid = TokenError("invalid_grant", "the code is wrong, expired or already used")
    row = db.scalar(
        select(OAuthCode).where(OAuthCode.code_hash == hash_token(code)).with_for_update()
    )
    if row is None:
        raise invalid
    if row.used_at:
        # Somebody else has the code too: end what it was exchanged for.
        grant = db.get(OAuthGrant, row.grant_id) if row.grant_id else None
        if grant:
            end_grant(db, grant, actor="system", reason="login code used twice")
        db.commit()
        raise invalid
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    if (
        row.expires_at < now
        or row.client_id != client_id
        or row.redirect_uri != redirect_uri
        or row.resource != resource
        or not _VERIFIER.fullmatch(verifier)
        or not hmac.compare_digest(challenge, row.challenge)
    ):
        raise invalid
    grant = OAuthGrant(
        user_id=row.user_id,
        client_id=row.client_id,
        client_name=row.client_name,
        scopes=row.scopes,
        resource=row.resource,
    )
    db.add(grant)
    db.flush()
    row.used_at, row.grant_id = now, grant.id
    tokens = _issue(db, grant, now)
    audit.record(
        db,
        user_id=grant.user_id,
        actor="user",
        action="create",
        object_type="assistant",
        object_id=grant.id,
        after={"name": grant.client_name, "client": grant.client_id, "scopes": grant.scopes},
    )
    db.commit()
    return tokens


def refresh(db: Session, *, token: str, client_id: str, resource: str) -> Tokens:
    now = datetime.now(UTC)
    invalid = TokenError("invalid_grant", "the refresh token is wrong or expired")
    row = db.scalar(
        select(OAuthToken)
        .where(OAuthToken.token_hash == hash_token(token), OAuthToken.kind == "refresh")
        .with_for_update()
    )
    if row is None or row.expires_at < now:
        raise invalid
    grant = db.get(OAuthGrant, row.grant_id)
    if grant is None or grant.client_id != client_id or grant.resource != resource:
        raise invalid
    if row.replaced_at and row.replaced_at < now - REUSE_GRACE:
        end_grant(db, grant, actor="system", reason="old refresh token used again")
        db.commit()
        raise invalid
    row.replaced_at = row.replaced_at or now
    db.execute(
        delete(OAuthToken).where(OAuthToken.grant_id == grant.id, OAuthToken.expires_at < now)
    )
    tokens = _issue(db, grant, now)
    db.commit()
    return tokens


def identify(db: Session, token: str, resource: str) -> Identity | None:
    """The approved assistant behind an access token, or None."""
    now = datetime.now(UTC)
    grant = db.scalar(
        select(OAuthGrant)
        .join(OAuthToken, OAuthToken.grant_id == OAuthGrant.id)
        .where(
            OAuthToken.token_hash == hash_token(token),
            OAuthToken.kind == "access",
            OAuthToken.expires_at > now,
            OAuthGrant.resource == resource,
        )
    )
    if grant is None:
        return None
    if grant.last_used_at is None or grant.last_used_at < now - timedelta(minutes=1):
        grant.last_used_at = now
        db.commit()
    return Identity(
        grant_id=grant.id,
        user_id=grant.user_id,
        actor=actor_name(grant),
        # Never more than what can be offered, whatever the row says.
        scopes=frozenset(grant.scopes) & frozenset(OFFERED),
    )


def connected(db: Session, user: User) -> list[OAuthGrant]:
    """The user's assistants that can still get in (without those idle for too long)."""
    alive = exists().where(
        OAuthToken.grant_id == OAuthGrant.id,
        OAuthToken.kind == "refresh",
        OAuthToken.expires_at > datetime.now(UTC),
    )
    return list(
        db.scalars(
            select(OAuthGrant).where(OAuthGrant.user_id == user.id, alive).order_by(OAuthGrant.id)
        )
    )
