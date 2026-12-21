"""Passcode gate for the hosted demo.

One shared passcode (ACCESS_PASSCODE) unlocks the site. After a correct entry we
set a signed, HttpOnly cookie, so the passcode itself is never stored in the
browser. Every page and API route is blocked without that cookie, which also
protects the paid endpoints (/api/token, /api/chat) from strangers.

Changing ACCESS_PASSCODE or ACCESS_SECRET logs everyone out.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from collections import defaultdict

from app.config import settings

COOKIE_NAME = "soki_access"
COOKIE_MAX_AGE = 7 * 24 * 3600  # one week

# Paths reachable without the cookie: the login page and its form handler.
PUBLIC_PATHS = {"/login", "/api/login", "/static/login.html", "/static/style.css"}

# Simple brute-force brake: per IP, 5 wrong tries then a 15 minute lockout.
# In memory, so on serverless it is per instance; the long random passcode is
# the real protection.
MAX_ATTEMPTS, LOCKOUT_SECONDS = 5, 15 * 60
_failures: dict[str, list[float]] = defaultdict(list)


def enabled() -> bool:
    return bool(settings.access_passcode)


def _key() -> bytes:
    # Signing key. Falls back to a hash of the passcode, so rotating the passcode
    # invalidates old cookies even if ACCESS_SECRET isn't set.
    secret = settings.access_secret or ("pc:" + settings.access_passcode)
    return hashlib.sha256(secret.encode()).digest()


def make_cookie() -> str:
    expires = str(int(time.time()) + COOKIE_MAX_AGE)
    sig = hmac.new(_key(), expires.encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def cookie_valid(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    expires, sig = value.split(".", 1)
    good = hmac.new(_key(), expires.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, good) and expires.isdigit() and int(expires) > time.time()


def locked_out(ip: str) -> bool:
    now = time.time()
    _failures[ip] = [t for t in _failures[ip] if now - t < LOCKOUT_SECONDS]
    return len(_failures[ip]) >= MAX_ATTEMPTS


def check_passcode(ip: str, attempt: str) -> bool:
    # compare_digest avoids leaking the passcode through response timing.
    ok = hmac.compare_digest(attempt.encode(), settings.access_passcode.encode())
    if ok:
        _failures.pop(ip, None)
    else:
        _failures[ip].append(time.time())
    return ok
