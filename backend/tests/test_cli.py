"""CLI commands used by deployments (NixOS module, compose): idempotent and file-based."""

import os

import pytest
from sqlalchemy import select

from tallied.cli import main
from tallied.db.models import ApiToken, NotificationChannel, User
from tallied.security import hash_token


def test_create_user_exist_ok(db):
    main(["create-user", "me@example.org", "--no-password", "--admin"])
    with pytest.raises(SystemExit):
        main(["create-user", "me@example.org", "--no-password"])
    main(["create-user", "me@example.org", "--no-password", "--exist-ok"])
    user = db.scalar(select(User).where(User.username == "me@example.org"))
    assert user is not None and user.is_admin and user.password_hash is None


def test_create_token_writes_private_file(db, tmp_path):
    main(["create-user", "me@example.org", "--no-password"])
    out = tmp_path / "token"
    main(
        [
            "create-token",
            "me@example.org",
            "--name",
            "mcp",
            "--scopes",
            "read",
            "--output",
            str(out),
        ]
    )
    assert oct(os.stat(out).st_mode & 0o777) == "0o600"
    first = out.read_text().strip()
    # Without --replace an existing token file is kept; with it the token rotates.
    main(["create-token", "me@example.org", "--name", "mcp", "--output", str(out)])
    assert out.read_text().strip() == first
    main(
        [
            "create-token",
            "me@example.org",
            "--name",
            "mcp",
            "--scopes",
            "read,write:rules",
            "--output",
            str(out),
            "--replace",
        ]
    )
    token = db.scalar(select(ApiToken).where(ApiToken.name == "mcp"))
    assert token is not None
    assert token.token_hash == hash_token(out.read_text().strip())
    assert token.scopes == ["read", "write:rules"]


def test_set_channel_upserts(db, tmp_path):
    main(["create-user", "me@example.org", "--no-password"])
    tok = tmp_path / "ntfy"
    tok.write_text("tk_secret\n")
    args = [
        "set-channel",
        "me@example.org",
        "--name",
        "phone",
        "--kind",
        "ntfy",
        "--url",
        "http://127.0.0.1:2586/money",
        "--token-file",
        str(tok),
    ]
    main([*args, "--events", "transaction.salary,bank.tan_required"])
    main([*args, "--priority", "4"])
    channels = db.scalars(select(NotificationChannel)).all()
    assert len(channels) == 1
    ch = channels[0]
    db.refresh(ch)
    assert ch.config == {"url": "http://127.0.0.1:2586/money", "token": "tk_secret", "priority": 4}
    assert ch.events == []
    with pytest.raises(SystemExit):
        main([*args, "--events", "no.such_event"])


def test_usernames_rename_and_admin(db, client, anon):
    from sqlalchemy import select

    from tallied.db.models import User
    from tests.conftest import PASSWORD

    main(["create-user", "old@example.org", "--no-password"])
    main(["rename-user", "old@example.org", "Timmy"])
    main(["rename-user", "old@example.org", "xy", "--if-exists"])  # gone: fine
    main(["make-admin", "timmy"])
    user = db.scalar(select(User).where(User.username == "timmy"))
    db.refresh(user)
    assert user.is_admin
    with pytest.raises(SystemExit):
        main(["create-user", "not a login", "--no-password"])
    with pytest.raises(SystemExit):
        main(["rename-user", "timmy", "owner@example.org"])  # taken

    import os

    os.environ["TALLIED_NEW_PASSWORD"] = PASSWORD
    try:
        main(["create-user", "sam", "--exist-ok"])
    finally:
        del os.environ["TALLIED_NEW_PASSWORD"]
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"username": "Sam", "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/me").json()["username"] == "sam"


def test_set_password(db, anon, monkeypatch):
    from tests.conftest import PASSWORD

    main(["create-user", "pat", "--no-password"])
    monkeypatch.setenv("TALLIED_NEW_PASSWORD", PASSWORD)
    main(["set-password", "Pat"])
    r = anon.post("/api/auth/login", json={"username": "pat", "password": PASSWORD})
    assert r.status_code == 200, r.text
    monkeypatch.setenv("TALLIED_NEW_PASSWORD", "short")
    with pytest.raises(SystemExit):
        main(["set-password", "pat"])
