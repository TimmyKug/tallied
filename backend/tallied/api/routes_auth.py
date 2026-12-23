"""Sign-up (first user), login/logout, profile, API tokens."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from tallied import audit
from tallied.api.deps import SESSION_COOKIE, Caller, get_caller, require_session_or_admin
from tallied.api.schemas import (
    LoginIn,
    PasswordChange,
    SignupIn,
    TokenCreated,
    TokenIn,
    TokenOut,
    UserOut,
    UserUpdate,
)
from tallied.config import Settings, get_settings
from tallied.db import get_db
from tallied.db.models import ApiToken, User
from tallied.db.models import Session as UserSession
from tallied.domain.defaults import seed_user
from tallied.oauth.grants import end_all
from tallied.security import SCOPES, hash_password, hash_token, new_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _start_session(
    db: Session, user: User, request: Request, response: Response, settings: Settings
) -> None:
    token = new_token("ts")
    expires = datetime.now(UTC) + timedelta(days=settings.session_days)
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=expires,
            user_agent=request.headers.get("user-agent", "")[:300],
        )
    )
    db.commit()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


class _FailureLimiter:
    """Failed logins per key (IP, username) in a sliding window, in memory (one API process)."""

    def __init__(self, limit: int = 10, window: timedelta = timedelta(minutes=15)):
        self.limit, self.window = limit, window
        self._fails: dict[str, list[datetime]] = {}

    def _recent(self, key: str) -> list[datetime]:
        cutoff = datetime.now(UTC) - self.window
        recent = [t for t in self._fails.get(key, []) if t > cutoff]
        if recent:
            self._fails[key] = recent
        else:
            self._fails.pop(key, None)
        return recent

    def blocked(self, key: str) -> bool:
        return len(self._recent(key)) >= self.limit

    def fail(self, key: str) -> None:
        self._fails.setdefault(key, []).append(datetime.now(UTC))
        if len(self._fails) > 10_000:  # don't grow without bound under a spray
            self._fails.pop(next(iter(self._fails)))

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


_limiter = _FailureLimiter()


@router.get("/status")
def auth_status(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Public: whether onboarding (first user) is still possible."""
    users = db.scalar(select(func.count()).select_from(User)) or 0
    return {"has_users": users > 0, "signup_open": settings.allow_signup and users == 0}


@router.post("/signup", response_model=UserOut, status_code=201)
def signup(
    body: SignupIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    users = db.scalar(select(func.count()).select_from(User)) or 0
    if users > 0 or not settings.allow_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "sign-up is closed")
    user = User(
        username=body.username.lower(),
        name=body.name,
        password_hash=hash_password(body.password),
        is_admin=True,
        settings={},
    )
    db.add(user)
    db.flush()
    seed_user(db, user)
    _start_session(db, user, request, response, settings)
    return user


@router.post("/login", response_model=UserOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    ip = request.client.host if request.client else "?"
    keys = (f"ip:{ip}", f"user:{body.username.lower()}")
    if any(_limiter.blocked(k) for k in keys):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "too many failed attempts; try again in 15 minutes"
        )
    user = db.scalar(select(User).where(User.username == body.username.lower()))
    if not verify_password(body.password, user.password_hash if user else None) or not user:
        for k in keys:
            _limiter.fail(k)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong username or password")
    _limiter.reset(f"user:{body.username.lower()}")
    _start_session(db, user, request, response, settings)
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        sess = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(cookie)))
        if sess:
            db.delete(sess)
            db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
def me(caller: Caller = Depends(get_caller)):
    return caller.user


@router.patch("/me", response_model=UserOut)
def update_me(
    body: UserUpdate,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    user = db.merge(caller.user)
    for key, value in body.model_dump(exclude_unset=True).items():
        if key == "settings" and value is not None:
            user.settings = {**(user.settings or {}), **value}
        elif value is not None:
            setattr(user, key, value)
    db.commit()
    return user


class ResetIn(BaseModel):
    confirm: str


@router.post("/me/reset")
def reset_me(
    body: ResetIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Delete all of the user's finance data and start over with the default categories.

    Kept: the login itself, password, sessions, API tokens, notification channels, preferences
    and the activity log. Confirmed by typing the username."""
    from tallied.domain.wipe import wipe_user_data

    user = db.merge(caller.user)
    if body.confirm.strip().lower() != user.username.lower():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "type your username to confirm")
    counts = wipe_user_data(db, user.id)
    seed_user(db, user)
    audit.record(
        db,
        user_id=user.id,
        actor=caller.actor,
        action="reset",
        object_type="user",
        object_id=user.id,
        before=counts,
        after=None,
    )
    db.commit()
    return {"deleted": counts}


class DeleteMeIn(BaseModel):
    confirm: str
    password: str | None = None


@router.post("/me/delete", status_code=204)
def delete_me(
    body: DeleteMeIn,
    response: Response,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    """Delete the signed-in account and everything in it."""
    from tallied.domain.wipe import delete_user

    user = db.merge(caller.user)
    if body.confirm.strip().lower() != user.username.lower():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "type your username to confirm")
    if user.password_hash and not verify_password(body.password or "", user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "password is wrong")
    others = db.scalar(select(func.count()).select_from(User).where(User.id != user.id))
    admins = db.scalar(
        select(func.count()).select_from(User).where(User.id != user.id, User.is_admin)
    )
    if user.is_admin and others and not admins:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "you're the only admin: make someone else admin first, or delete the other accounts",
        )
    delete_user(db, user.id)
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChange,
    request: Request,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    user = db.merge(caller.user)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "current password is wrong")
    user.password_hash = hash_password(body.new_password)
    # Whoever knew the old password is out: other browsers and connected assistants. API
    # tokens stay (the mobile app and scripts use them); revoke those in the settings.
    cookie = request.cookies.get(SESSION_COOKIE)
    db.execute(
        delete(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.token_hash != (hash_token(cookie) if cookie else ""),
        )
    )
    end_all(db, user.id)
    db.commit()


@router.get("/scopes")
def scopes():
    return SCOPES


@router.get("/tokens", response_model=list[TokenOut])
def list_tokens(caller: Caller = Depends(require_session_or_admin), db: Session = Depends(get_db)):
    return db.scalars(
        select(ApiToken).where(ApiToken.user_id == caller.user.id).order_by(ApiToken.id)
    ).all()


@router.post("/tokens", response_model=TokenCreated, status_code=201)
def create_token(
    body: TokenIn,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    unknown = set(body.scopes) - set(SCOPES)
    if unknown or not body.scopes:
        raise HTTPException(422, f"unknown scopes: {sorted(unknown)}" if unknown else "no scopes")
    token = new_token("tal")
    row = ApiToken(
        user_id=caller.user.id,
        name=body.name,
        token_hash=hash_token(token),
        prefix=token[:8],
        scopes=sorted(set(body.scopes)),
        expires_at=body.expires_at,
    )
    db.add(row)
    db.flush()
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="api_token",
        object_id=row.id,
        after={"name": row.name, "scopes": row.scopes},
    )
    db.commit()
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=token)


@router.delete("/tokens/{token_id}", status_code=204)
def delete_token(
    token_id: int,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    row = db.get(ApiToken, token_id)
    if not row or row.user_id != caller.user.id:
        raise HTTPException(404, "token not found")
    db.delete(row)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="api_token",
        object_id=token_id,
        before={"name": row.name},
    )
    db.commit()
