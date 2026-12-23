"""Login for the MCP server: discovery documents, approval by the user, tokens, and the list
of connected assistants. Everything but that list is 404 unless ``mcp_public_url`` is set."""

from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from tallied.api.deps import Caller, get_caller, require_session_or_admin
from tallied.config import Settings, get_settings
from tallied.db import get_db, get_sessionmaker
from tallied.db.models import OAuthGrant
from tallied.oauth import clients, grants
from tallied.security import SCOPES

router = APIRouter(tags=["assistants"])

AUTH_SERVER_PATH = "/.well-known/oauth-authorization-server"
RESOURCE_PATH = "/.well-known/oauth-protected-resource/mcp"
TOKEN_PATH = "/api/oauth/token"
MCP_PATH = "/mcp"
# All that the assistant's servers need; the only paths served on a separate public host.
PUBLIC_PATHS = frozenset({AUTH_SERVER_PATH, RESOURCE_PATH, TOKEN_PATH, MCP_PATH})

_MAX_FORM = 16_000


def _enabled(settings: Settings = Depends(get_settings)) -> Settings:
    if not settings.mcp_public_url:
        raise HTTPException(404, "not found")
    return settings


@router.get(AUTH_SERVER_PATH, include_in_schema=False)
def authorization_server(settings: Settings = Depends(_enabled)):
    return {
        "issuer": settings.mcp_public_url,
        "authorization_endpoint": f"{settings.base_url.rstrip('/')}/oauth/authorize",
        "token_endpoint": f"{settings.mcp_public_url}{TOKEN_PATH}",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
        "scopes_supported": list(grants.OFFERED),
    }


@router.get(RESOURCE_PATH, include_in_schema=False)
def protected_resource(settings: Settings = Depends(_enabled)):
    return {
        "resource": settings.mcp_resource,
        "resource_name": "Tallied",
        "authorization_servers": [settings.mcp_public_url],
        "bearer_methods_supported": ["header"],
        "scopes_supported": list(grants.OFFERED),
    }


@router.get("/.well-known/{path:path}", include_in_schema=False)
def unknown_well_known(path: str):
    """Not the web app's page: clients probe these paths and would take a 200 for an answer."""
    raise HTTPException(404, "not found")


# --- approval, in the user's browser -------------------------------------------------------


class AuthorizeParams(BaseModel):
    client_id: str = Field(max_length=500)
    redirect_uri: str = Field(max_length=1000)
    response_type: str = ""
    code_challenge: str = ""
    code_challenge_method: str = ""
    scope: str = Field("", max_length=1000)
    state: str | None = Field(None, max_length=4000)
    resource: str = Field("", max_length=500)


class AuthorizeInfo(BaseModel):
    client_name: str
    # Where the assistant's description comes from, and where the browser is sent afterwards.
    # Unlike the name, these can't be made up.
    client_host: str
    redirect_host: str
    # It returns to a program on this computer, which any program there could be.
    local: bool
    scopes: dict[str, str]


class Decision(AuthorizeParams):
    decision: Literal["allow", "deny"]
    scopes: list[str] = []


class RedirectOut(BaseModel):
    redirect: str


def _browser(caller: Caller = Depends(get_caller)) -> Caller:
    """The person at the browser: no token, not even an admin one, may approve an assistant."""
    if not caller.is_session:
        raise HTTPException(403, "sign in with your password to connect an assistant")
    return caller


def _same_url(a: str, b: str) -> bool:
    def norm(u: str) -> tuple[str, str, str, str]:
        p = urlsplit(u)
        return p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query

    try:
        return norm(a) == norm(b)
    except ValueError:
        return False


def _check(p: AuthorizeParams, settings: Settings) -> tuple[clients.Client, list[str]]:
    """The assistant and the permissions it may be given. Problems are shown to the user and
    never sent back to an address that hasn't been verified."""
    try:
        client = clients.fetch(p.client_id)
    except clients.ClientError as e:
        raise HTTPException(400, str(e)) from None
    if not clients.redirect_allowed(client, p.redirect_uri):
        raise HTTPException(400, f"the return address isn't one that {client.host} lists")
    if p.response_type != "code":
        raise HTTPException(400, "unsupported response_type")
    if p.code_challenge_method != "S256" or not grants.valid_challenge(p.code_challenge):
        raise HTTPException(400, "the assistant must use PKCE with S256")
    if p.resource and not _same_url(p.resource, settings.mcp_resource):
        raise HTTPException(400, f"this request is for another server ({p.resource[:100]})")
    asked = set(p.scope.split()) - {"offline_access"}  # asked for by habit; always on here
    offered = [s for s in grants.OFFERED if not asked or s in asked]
    if not offered:
        raise HTTPException(400, "the assistant asks for permissions that can't be given")
    # Every other permission implies reading, so it is always listed.
    return client, ["read", *(s for s in offered if s != "read")]


@router.get("/api/oauth/authorize", response_model=AuthorizeInfo)
def authorize_info(
    params: AuthorizeParams = Depends(),
    settings: Settings = Depends(_enabled),
    caller: Caller = Depends(_browser),
):
    client, offered = _check(params, settings)
    return AuthorizeInfo(
        client_name=client.name,
        client_host=client.host,
        redirect_host=urlsplit(params.redirect_uri).hostname or "",
        local=clients.is_loopback(params.redirect_uri),
        scopes={s: SCOPES[s] for s in offered},
    )


@router.post("/api/oauth/authorize", response_model=RedirectOut)
def authorize(
    body: Decision,
    settings: Settings = Depends(_enabled),
    caller: Caller = Depends(_browser),
    db: Session = Depends(get_db),
):
    client, offered = _check(body, settings)
    answer: dict[str, str] = {}
    if body.decision == "deny":
        answer["error"] = "access_denied"
    else:
        if set(body.scopes) - set(offered):
            raise HTTPException(400, "these permissions can't be given to an assistant")
        answer["code"] = grants.new_code(
            db,
            user_id=caller.user.id,
            client_id=client.id,
            client_name=client.name,
            redirect_uri=body.redirect_uri,
            scopes=[s for s in offered if s == "read" or s in body.scopes],
            resource=settings.mcp_resource,
            challenge=body.code_challenge,
        )
        db.commit()
    if body.state is not None:
        answer["state"] = body.state
    answer["iss"] = settings.mcp_public_url
    url = urlsplit(body.redirect_uri)
    query = urlencode([*parse_qsl(url.query, keep_blank_values=True), *answer.items()])
    return RedirectOut(redirect=urlunsplit(url._replace(query=query)))


# --- tokens, for the assistant's servers ---------------------------------------------------


def _token(form: dict[str, str], settings: Settings) -> grants.Tokens:
    resource = form.get("resource")
    if resource and not _same_url(resource, settings.mcp_resource):
        raise grants.TokenError("invalid_target", "unknown resource")
    client_id = form.get("client_id", "")
    with get_sessionmaker()() as db:
        match form.get("grant_type"):
            case "authorization_code":
                return grants.exchange_code(
                    db,
                    code=form.get("code", ""),
                    client_id=client_id,
                    redirect_uri=form.get("redirect_uri", ""),
                    verifier=form.get("code_verifier", ""),
                    resource=settings.mcp_resource,
                )
            case "refresh_token":
                return grants.refresh(
                    db,
                    token=form.get("refresh_token", ""),
                    client_id=client_id,
                    resource=settings.mcp_resource,
                )
    raise grants.TokenError("unsupported_grant_type", "use authorization_code or refresh_token")


async def _form(request: Request) -> dict[str, str]:
    """Read the form ourselves: anyone can post here, so stop at a small size."""
    bad = grants.TokenError("invalid_request", "send one small URL-encoded form")
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/x-www-form-urlencoded":
        raise bad
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_FORM:
            raise bad
    try:
        pairs = parse_qsl(body.decode(), keep_blank_values=True, max_num_fields=20)
    except ValueError:
        raise bad from None
    form = dict(pairs)
    if len(form) != len(pairs):  # OAuth forbids repeated parameters
        raise bad
    return form


@router.post(TOKEN_PATH, include_in_schema=False)
async def token(request: Request, settings: Settings = Depends(_enabled)):
    headers = {"Cache-Control": "no-store"}
    try:
        tokens = await run_in_threadpool(_token, await _form(request), settings)
    except grants.TokenError as e:
        return JSONResponse(
            {"error": e.error, "error_description": e.description}, 400, headers=headers
        )
    return JSONResponse(
        {
            "access_token": tokens.access,
            "token_type": "Bearer",
            "expires_in": int(grants.ACCESS_TTL.total_seconds()),
            "refresh_token": tokens.refresh,
            "scope": " ".join(tokens.scopes),
        },
        headers=headers,
    )


# --- connected assistants ------------------------------------------------------------------


class AssistantOut(BaseModel):
    id: int
    name: str
    host: str
    scopes: list[str]
    created_at: str
    last_used_at: str | None


class AssistantsOut(BaseModel):
    # The address to paste into an assistant; null when the login is off.
    url: str | None
    connected: list[AssistantOut]


@router.get("/api/oauth/assistants", response_model=AssistantsOut)
def list_assistants(
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return AssistantsOut(
        url=settings.mcp_resource if settings.mcp_public_url else None,
        connected=[
            AssistantOut(
                id=g.id,
                name=g.client_name,
                host=urlsplit(g.client_id).hostname or "",
                scopes=g.scopes,
                created_at=g.created_at.isoformat(),
                last_used_at=g.last_used_at.isoformat() if g.last_used_at else None,
            )
            for g in grants.connected(db, caller.user)
        ],
    )


@router.delete("/api/oauth/assistants/{grant_id}", status_code=204)
def disconnect(
    grant_id: int,
    caller: Caller = Depends(require_session_or_admin),
    db: Session = Depends(get_db),
):
    grant = db.get(OAuthGrant, grant_id)
    if not grant or grant.user_id != caller.user.id:
        raise HTTPException(404, "assistant not found")
    grants.end_grant(db, grant, actor=caller.actor)
    db.commit()
