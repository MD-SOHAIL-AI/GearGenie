"""Passwords, sessions and role checks."""
import hashlib
import hmac
import os
import time
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .config import get_settings
from .db import User, get_db

ROLES = ("technician", "supervisor", "admin")  # each role includes the ones before it
COOKIE = "gg_session"
SESSION_HOURS = 12
_failures: dict[str, list[float]] = {}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, _, digest = stored.partition("$")
    check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(check.hex(), digest)


def check_rate(username: str) -> None:
    recent = [t for t in _failures.get(username, []) if time.time() - t < 300]
    _failures[username] = recent
    if len(recent) >= 8:
        raise HTTPException(429, "Too many failed attempts. Wait five minutes.")


def record_failure(username: str) -> None:
    _failures.setdefault(username, []).append(time.time())


def make_token(user: User) -> str:
    expires = datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)
    return jwt.encode({"sub": str(user.id), "exp": expires}, get_settings().secret(), algorithm="HS256")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Please sign in.")
    try:
        data = jwt.decode(token, get_settings().secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Your session has expired. Sign in again.") from None
    user = db.get(User, int(data["sub"]))  # role is read from the database, so changes apply at once
    if user is None:
        raise HTTPException(401, "This account no longer exists.")
    return user


def require(role: str):
    def check(user: User = Depends(current_user)) -> User:
        if ROLES.index(user.role) < ROLES.index(role):
            raise HTTPException(403, f"This needs the {role} role.")
        return user
    return check
