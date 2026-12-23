"""Request context: who is calling, with which permissions."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from tallied.db import get_db
from tallied.db.models import ApiToken, User
from tallied.db.models import Session as UserSession
from tallied.security import hash_token

SESSION_COOKIE = "tallied_session"


@dataclass
class Caller:
    user: User
    # "user" for browser sessions, "token:<name>" for API tokens.
    actor: str
    scopes: set[str] = field(default_factory=set)
    is_session: bool = False

    def allows(self, scope: str) -> bool:
        if self.is_session or "admin" in self.scopes:
            return True
        if scope == "read":
            return bool(self.scopes)
        if scope.startswith("write:") and "write:transactions" in self.scopes:
            return scope != "admin"
        return scope in self.scopes

    @property
    def is_user(self) -> bool:
        """True for the human (browser session or admin token): owner-only endpoints."""
        return self.is_session or "admin" in self.scopes

    @property
    def acts_as_owner(self) -> bool:
        """Edits count as the owner's own (lock fields, train the classifier): the human, or a
        token with ``as:owner`` (a service applying changes the owner approved). Unlike
        ``is_user`` this opens no owner-only endpoint."""
        return self.is_user or "as:owner" in self.scopes


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")


def get_caller(
    request: Request,
    db: Session = Depends(get_db),
) -> Caller:
    # A tool call of our own MCP server, already authenticated (tallied/mcp/remote.py).
    assistant = request.scope.get("tallied.assistant")
    if assistant is not None:
        user = db.get(User, assistant.user_id)
        if user is None:
            raise _unauthorized()
        return Caller(user=user, actor=assistant.actor, scopes=set(assistant.scopes))

    now = datetime.now(UTC)
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = db.scalar(
            select(ApiToken).where(ApiToken.token_hash == hash_token(auth[7:].strip()))
        )
        if not token or (token.expires_at and token.expires_at < now):
            raise _unauthorized()
        token.last_used_at = now
        db.commit()
        return Caller(user=token.user, actor=f"token:{token.name}", scopes=set(token.scopes))

    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        sess = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(cookie)))
        if sess and sess.expires_at > now:
            return Caller(user=sess.user, actor="user", is_session=True)

    raise _unauthorized()


def require(scope: str):
    """Dependency factory: caller must have `scope`."""

    def dep(caller: Caller = Depends(get_caller)) -> Caller:
        if not caller.allows(scope):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"token lacks scope {scope!r}")
        return caller

    return dep


def require_session_or_admin(caller: Caller = Depends(get_caller)) -> Caller:
    if not caller.is_user:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only the account owner may do this")
    return caller
