"""Account and audit API for the local network control plane."""

import hashlib
import hmac
import re
import secrets
from collections import defaultdict, deque
from datetime import datetime, timezone
from ipaddress import ip_address
from threading import Lock
from time import monotonic, time
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import SessionLocal
from .network_auth_models import NetworkAuditEvent, NetworkAuthSession, NetworkUser


class PrivateAuthRoute(APIRoute):
    """Avoid browser caches and never echo credential input in validation errors."""

    def get_route_handler(self):
        original_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                response = await original_handler(request)
            except RequestValidationError:
                response = JSONResponse(
                    status_code=422,
                    content={"detail": "Dữ liệu tài khoản không hợp lệ."},
                )
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store"}
                raise
            response.headers["Cache-Control"] = "no-store"
            return response

        return handler


router = APIRouter(prefix="/api/network/auth", tags=["network-auth"], route_class=PrivateAuthRoute)
bearer = HTTPBearer(auto_error=False)
Role = Literal["admin", "operator", "viewer"]
Outcome = Literal["success", "failure", "denied"]
PASSWORD_MINIMUM = 15
PASSWORD_MAXIMUM = 256
PBKDF2_ITERATIONS = 600_000
SESSION_TTL_SECONDS = 8 * 60 * 60
LOGIN_WINDOW_SECONDS = 60
LOGIN_ACCOUNT_LIMIT = 5
LOGIN_GLOBAL_LIMIT = 30
MAX_TRACKED_ACCOUNTS = 256

_username_pattern = re.compile(r"[a-z0-9][a-z0-9._-]{2,39}")
_identifier_pattern = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,119}")
_token_pattern = re.compile(r"[a-zA-Z0-9_-]{43}")
_attempt_lock = Lock()
_account_attempts: dict[str, deque[float]] = defaultdict(deque)
_global_attempts: deque[float] = deque()


class AuthUser(BaseModel):
    id: int
    username: str
    role: Role


class ManagedUser(AuthUser):
    active: bool
    created_at: datetime


class LoginCredentials(BaseModel):
    username: str
    password: SecretStr


class LoginResult(BaseModel):
    token: str
    user: AuthUser


class AuthStatus(BaseModel):
    configured: bool
    user: AuthUser | None


class UserCreate(LoginCredentials):
    role: Role


class UserUpdate(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: SecretStr | None = None


class AuditRecord(BaseModel):
    id: int
    created_at: datetime
    actor_id: int | None
    actor_username: str | None
    action: str
    outcome: Outcome
    subject: str | None


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_username(value: str) -> str:
    username = value.lower()
    if not _username_pattern.fullmatch(username):
        raise HTTPException(422, "Tên đăng nhập phải có 3–40 ký tự chữ, số, dấu chấm, gạch dưới hoặc gạch nối.")
    return username


def _valid_password(password: SecretStr) -> str:
    value = password.get_secret_value()
    if not PASSWORD_MINIMUM <= len(value) <= PASSWORD_MAXIMUM:
        raise HTTPException(422, "Mật khẩu phải có từ 15 đến 256 ký tự.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise HTTPException(422, "Mật khẩu chứa ký tự không hợp lệ.") from exc
    return value


def _derive_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS,
    ).hex()


def _new_password(password: SecretStr) -> tuple[str, str]:
    validated = _valid_password(password)
    salt = secrets.token_hex(16)
    return salt, _derive_password(validated, salt)


def _password_matches(password: str, user: NetworkUser | None) -> bool:
    if not 1 <= len(password) <= PASSWORD_MAXIMUM:
        return False
    salt = user.password_salt if user else "00" * 16
    expected = user.password_hash if user else "00" * 32
    try:
        matched = hmac.compare_digest(_derive_password(password, salt), expected)
    except UnicodeEncodeError:
        return False
    return bool(user and user.active and matched)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _auth_user(user: NetworkUser) -> AuthUser:
    return AuthUser(id=user.id, username=user.username, role=user.role)


def _managed_user(user: NetworkUser) -> ManagedUser:
    return ManagedUser(**_auth_user(user).model_dump(), active=user.active, created_at=_utc(user.created_at))


def _issue_session(session: Session, user: NetworkUser) -> LoginResult:
    now = int(time())
    session.execute(delete(NetworkAuthSession).where(NetworkAuthSession.expires_at <= now))
    token = secrets.token_urlsafe(32)
    session.add(NetworkAuthSession(
        token_hash=_token_hash(token), user_id=user.id, expires_at=now + SESSION_TTL_SECONDS,
    ))
    return LoginResult(token=token, user=_auth_user(user))


def _session_user(session: Session, credentials: HTTPAuthorizationCredentials | None) -> AuthUser | None:
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    if not _token_pattern.fullmatch(credentials.credentials):
        return None
    record = session.get(NetworkAuthSession, _token_hash(credentials.credentials))
    if record is None or record.expires_at <= int(time()):
        return None
    user = session.get(NetworkUser, record.user_id)
    return _auth_user(user) if user and user.active else None


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def require_user(credentials: Credentials) -> AuthUser:
    with SessionLocal() as session:
        user = _session_user(session, credentials)
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Vui lòng đăng nhập để tiếp tục.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_operator(user: Annotated[AuthUser, Depends(require_user)]) -> AuthUser:
    if user.role not in {"admin", "operator"}:
        audit_event(user, "auth.access", "denied", "operator")
        raise HTTPException(403, "Bạn cần quyền operator hoặc admin.")
    return user


def require_admin(user: Annotated[AuthUser, Depends(require_user)]) -> AuthUser:
    if user.role != "admin":
        audit_event(user, "auth.access", "denied", "admin")
        raise HTTPException(403, "Bạn cần quyền admin.")
    return user


def _audit(session: Session, actor: AuthUser | None, action: str,
           outcome: Outcome = "success", subject: str | None = None) -> None:
    # Event names and subjects are controlled identifiers, never request data,
    # IP addresses, configuration text, bearer tokens or key material.
    if not _identifier_pattern.fullmatch(action):
        raise ValueError("Invalid audit action")
    if subject is not None:
        try:
            ip_address(subject)
        except ValueError:
            if not _identifier_pattern.fullmatch(subject) or _token_pattern.fullmatch(subject):
                subject = None
        else:
            subject = None
    session.add(NetworkAuditEvent(
        actor_id=actor.id if actor else None,
        actor_username=actor.username if actor else None,
        action=action, outcome=outcome, subject=subject,
    ))


def audit_event(actor: AuthUser | None, action: str, outcome: Outcome = "success",
                subject: str | None = None) -> None:
    """Record a control-plane event using safe action/subject identifiers."""
    with SessionLocal.begin() as session:
        _audit(session, actor, action, outcome, subject)


def _prune_attempts(attempts: deque[float], cutoff: float) -> None:
    while attempts and attempts[0] <= cutoff:
        attempts.popleft()


def _reserve_login_attempt(username: str) -> None:
    now = monotonic()
    cutoff = now - LOGIN_WINDOW_SECONDS
    with _attempt_lock:
        _prune_attempts(_global_attempts, cutoff)
        for name, attempts in list(_account_attempts.items()):
            _prune_attempts(attempts, cutoff)
            if not attempts:
                del _account_attempts[name]
        if len(_global_attempts) >= LOGIN_GLOBAL_LIMIT:
            raise HTTPException(429, "Quá nhiều lần đăng nhập. Vui lòng thử lại sau.", headers={"Retry-After": "60"})
        if username not in _account_attempts and len(_account_attempts) >= MAX_TRACKED_ACCOUNTS:
            raise HTTPException(429, "Tạm giới hạn đăng nhập. Vui lòng thử lại sau.", headers={"Retry-After": "60"})
        attempts = _account_attempts[username]
        if len(attempts) >= LOGIN_ACCOUNT_LIMIT:
            raise HTTPException(429, "Quá nhiều lần đăng nhập. Vui lòng thử lại sau.", headers={"Retry-After": "60"})
        _global_attempts.append(now)
        attempts.append(now)


def _clear_login_attempts(username: str) -> None:
    with _attempt_lock:
        _account_attempts.pop(username, None)


def _begin_write(session: Session) -> None:
    # The application intentionally uses SQLite; reserve its write lock before
    # checking account invariants to avoid simultaneous bootstrap or admin loss.
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")


def _recheck_admin(session: Session, credentials: Credentials, actor: AuthUser) -> None:
    current = _session_user(session, credentials)
    if current is None:
        raise HTTPException(401, "Phiên đăng nhập đã hết hiệu lực.")
    if current.id != actor.id or current.role != "admin":
        raise HTTPException(403, "Bạn cần quyền admin.")


def _require_local_bootstrap(request: Request) -> None:
    hosts = {"localhost", "127.0.0.1", "::1"}
    origin = request.headers.get("origin")
    if request.url.hostname not in hosts:
        raise HTTPException(403, "Thiết lập tài khoản đầu tiên chỉ được thực hiện trên localhost.")
    if origin:
        try:
            parsed = urlsplit(origin)
            valid_origin = parsed.scheme in {"http", "https"} and parsed.hostname in hosts
        except ValueError:
            valid_origin = False
        if not valid_origin:
            raise HTTPException(403, "Nguồn yêu cầu thiết lập tài khoản không hợp lệ.")


@router.get("/status")
def auth_status(credentials: Credentials) -> AuthStatus:
    with SessionLocal() as session:
        configured = session.scalar(select(func.count()).select_from(NetworkUser)) > 0
        return AuthStatus(configured=configured, user=_session_user(session, credentials))


@router.post("/bootstrap", status_code=201)
def bootstrap(request: LoginCredentials, http_request: Request) -> LoginResult:
    _require_local_bootstrap(http_request)
    username = _normalize_username(request.username)
    # The state is checked again after acquiring the write lock, permitting
    # exactly one bootstrap account even when requests arrive simultaneously.
    with SessionLocal() as session:
        if session.scalar(select(func.count()).select_from(NetworkUser)):
            raise HTTPException(409, "Hệ thống đã được thiết lập.")
    salt, digest = _new_password(request.password)
    with SessionLocal.begin() as session:
        _begin_write(session)
        if session.scalar(select(func.count()).select_from(NetworkUser)):
            raise HTTPException(409, "Hệ thống đã được thiết lập.")
        user = NetworkUser(username=username, password_salt=salt, password_hash=digest,
                           role="admin", active=True)
        session.add(user)
        session.flush()
        result = _issue_session(session, user)
        _audit(session, result.user, "auth.bootstrap", subject=str(user.id))
        return result


@router.post("/login")
def login(request: LoginCredentials) -> LoginResult:
    try:
        username = _normalize_username(request.username)
    except HTTPException:
        username = "invalid-username"
    _reserve_login_attempt(username)
    password = request.password.get_secret_value()

    with SessionLocal() as session:
        user = session.scalar(select(NetworkUser).where(NetworkUser.username == username)) if (
            _username_pattern.fullmatch(request.username.lower())
        ) else None
        if not _password_matches(password, user):
            user_id = None
        else:
            user_id = user.id
            verified_hash = user.password_hash
    if user_id is None:
        audit_event(None, "auth.login", "failure")
        raise HTTPException(401, "Tên đăng nhập hoặc mật khẩu không đúng.")

    # Recheck account state because a concurrent admin can revoke access
    # while password verification runs.
    with SessionLocal.begin() as session:
        _begin_write(session)
        user = session.get(NetworkUser, user_id)
        if user is not None and user.active and hmac.compare_digest(user.password_hash, verified_hash):
            result = _issue_session(session, user)
            _audit(session, result.user, "auth.login")
        else:
            _audit(session, None, "auth.login", "failure")
            result = None
    if result is None:
        raise HTTPException(401, "Tên đăng nhập hoặc mật khẩu không đúng.")
    _clear_login_attempts(username)
    return result


@router.post("/logout", status_code=204)
def logout(credentials: Credentials) -> Response:
    if credentials and _token_pattern.fullmatch(credentials.credentials):
        with SessionLocal.begin() as session:
            user = _session_user(session, credentials)
            session.execute(delete(NetworkAuthSession).where(
                NetworkAuthSession.token_hash == _token_hash(credentials.credentials)
            ))
            if user:
                _audit(session, user, "auth.logout")
    return Response(status_code=204)


@router.get("/users")
def users(actor: Annotated[AuthUser, Depends(require_admin)]) -> list[ManagedUser]:
    with SessionLocal() as session:
        records = session.scalars(select(NetworkUser).order_by(NetworkUser.id)).all()
        return [_managed_user(user) for user in records]


@router.post("/users", status_code=201)
def create_user(request: UserCreate,
                actor: Annotated[AuthUser, Depends(require_admin)], credentials: Credentials) -> ManagedUser:
    username = _normalize_username(request.username)
    salt, digest = _new_password(request.password)
    try:
        with SessionLocal.begin() as session:
            _begin_write(session)
            _recheck_admin(session, credentials, actor)
            if session.scalar(select(NetworkUser.id).where(NetworkUser.username == username)) is not None:
                raise HTTPException(409, "Tên đăng nhập đã tồn tại.")
            user = NetworkUser(username=username, password_salt=salt, password_hash=digest,
                               role=request.role, active=True)
            session.add(user)
            session.flush()
            _audit(session, actor, "auth.user.create", subject=str(user.id))
            return _managed_user(user)
    except IntegrityError as exc:
        raise HTTPException(409, "Tên đăng nhập đã tồn tại.") from exc


@router.patch("/users/{user_id}")
def update_user(user_id: int, request: UserUpdate,
                actor: Annotated[AuthUser, Depends(require_admin)], credentials: Credentials) -> ManagedUser:
    replacement = _new_password(request.password) if request.password is not None else None
    with SessionLocal.begin() as session:
        _begin_write(session)
        _recheck_admin(session, credentials, actor)
        user = session.get(NetworkUser, user_id)
        if user is None:
            raise HTTPException(404, "Không tìm thấy tài khoản.")
        role = request.role if request.role is not None else user.role
        active = request.active if request.active is not None else user.active
        if user.active and user.role == "admin" and (role != "admin" or not active):
            count = session.scalar(select(func.count()).select_from(NetworkUser).where(
                NetworkUser.role == "admin", NetworkUser.active.is_(True)
            ))
            if count <= 1:
                raise HTTPException(409, "Hệ thống cần ít nhất một tài khoản admin đang hoạt động.")

        changed = role != user.role or active != user.active or replacement is not None
        user.role, user.active = role, active
        if replacement:
            user.password_salt, user.password_hash = replacement
        if changed:
            session.execute(delete(NetworkAuthSession).where(NetworkAuthSession.user_id == user_id))
            _audit(session, actor, "auth.user.update", subject=str(user_id))
        return _managed_user(user)


@router.get("/audit")
def audit(actor: Annotated[AuthUser, Depends(require_admin)],
          limit: int = Query(100, ge=1, le=1000)) -> list[AuditRecord]:
    with SessionLocal() as session:
        records = session.scalars(select(NetworkAuditEvent).order_by(NetworkAuditEvent.id.desc()).limit(limit)).all()
        return [AuditRecord(
            id=row.id, created_at=_utc(row.created_at), actor_id=row.actor_id,
            actor_username=row.actor_username, action=row.action, outcome=row.outcome,
            subject=row.subject,
        ) for row in records]
