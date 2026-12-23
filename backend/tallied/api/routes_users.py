"""Admins manage the accounts on this Tallied: list, add, rename, admin rights, password,
delete. Signed-in admins only (never API tokens). The last admin can't be demoted or
deleted, and nobody deletes themselves here (that's Settings → Profile → Delete account)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tallied import audit
from tallied.api.deps import Caller, require_session_or_admin
from tallied.api.schemas import check_login
from tallied.db import get_db
from tallied.db.models import Session as UserSession
from tallied.db.models import User
from tallied.domain.defaults import seed_user
from tallied.domain.wipe import delete_user
from tallied.oauth.grants import end_all
from tallied.security import hash_password

router = APIRouter(prefix="/api/users", tags=["users"])


class UserRow(BaseModel):
    id: int
    username: str
    name: str
    is_admin: bool
    has_password: bool
    created_at: datetime
    last_seen: datetime | None


class UserCreate(BaseModel):
    username: str
    name: str = ""
    password: str = Field(min_length=10, max_length=200)
    is_admin: bool = False

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        return check_login(v)


class UserPatch(BaseModel):
    username: str | None = None
    name: str | None = None
    is_admin: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=200)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str | None) -> str | None:
        return None if v is None else check_login(v)


def _admin(caller: Caller = Depends(require_session_or_admin)) -> Caller:
    if not caller.user.is_admin:
        raise HTTPException(403, "only admins manage users")
    return caller


def _row(db: Session, u: User) -> UserRow:
    last = db.scalar(select(func.max(UserSession.created_at)).where(UserSession.user_id == u.id))
    return UserRow(
        id=u.id,
        username=u.username,
        name=u.name,
        is_admin=u.is_admin,
        has_password=bool(u.password_hash),
        created_at=u.created_at,
        last_seen=last,
    )


def _get(db: Session, user_id: int) -> User:
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "no such user")
    return u


def _other_admins(db: Session, user_id: int) -> int:
    return (
        db.scalar(select(func.count()).select_from(User).where(User.is_admin, User.id != user_id))
        or 0
    )


def _taken(db: Session, username: str, user_id: int | None = None) -> None:
    q = select(User.id).where(User.username == username)
    if user_id is not None:
        q = q.where(User.id != user_id)
    if db.scalar(q):
        raise HTTPException(409, f"the username {username!r} is taken")


@router.get("", response_model=list[UserRow])
def list_users(caller: Caller = Depends(_admin), db: Session = Depends(get_db)):
    return [_row(db, u) for u in db.scalars(select(User).order_by(User.id))]


@router.post("", response_model=UserRow, status_code=201)
def create_user(body: UserCreate, caller: Caller = Depends(_admin), db: Session = Depends(get_db)):
    _taken(db, body.username)
    u = User(
        username=body.username,
        name=body.name,
        is_admin=body.is_admin,
        password_hash=hash_password(body.password),
        settings={},
    )
    db.add(u)
    db.flush()
    seed_user(db, u)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="create",
        object_type="user",
        object_id=u.id,
        before=None,
        after={"username": u.username, "is_admin": u.is_admin},
    )
    db.commit()
    return _row(db, u)


@router.patch("/{user_id}", response_model=UserRow)
def update_user(
    user_id: int, body: UserPatch, caller: Caller = Depends(_admin), db: Session = Depends(get_db)
):
    u = _get(db, user_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("is_admin") is False and u.is_admin and not _other_admins(db, u.id):
        raise HTTPException(409, "this is the last admin; make someone else admin first")
    if data.get("username"):
        _taken(db, data["username"], u.id)
        u.username = data["username"]
    if data.get("name") is not None:
        u.name = data["name"]
    if data.get("is_admin") is not None:
        u.is_admin = data["is_admin"]
    if data.get("password"):
        u.password_hash = hash_password(data["password"])
        if u.id != caller.user.id:  # sign them out everywhere
            for s in db.scalars(select(UserSession).where(UserSession.user_id == u.id)):
                db.delete(s)
        end_all(db, u.id)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="update",
        object_type="user",
        object_id=u.id,
        before=None,
        after={k: ("(changed)" if k == "password" else v) for k, v in data.items()},
    )
    db.commit()
    return _row(db, u)


@router.delete("/{user_id}", status_code=204)
def remove_user(user_id: int, caller: Caller = Depends(_admin), db: Session = Depends(get_db)):
    u = _get(db, user_id)
    if u.id == caller.user.id:
        raise HTTPException(409, "delete your own account under Settings → Profile")
    if u.is_admin and not _other_admins(db, u.id):
        raise HTTPException(409, "this is the last admin")
    name = u.username
    delete_user(db, u.id)
    audit.record(
        db,
        user_id=caller.user.id,
        actor=caller.actor,
        action="delete",
        object_type="user",
        object_id=user_id,
        before={"username": name},
        after=None,
    )
    db.commit()
