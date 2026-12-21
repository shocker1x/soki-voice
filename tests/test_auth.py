"""Passcode gate tests. No keys or network needed."""
import time
from types import SimpleNamespace

from app import auth


def _use(monkeypatch, passcode="open-sesame-42", secret=""):
    monkeypatch.setattr(auth, "settings", SimpleNamespace(access_passcode=passcode, access_secret=secret))
    auth._failures.clear()


def test_correct_passcode_and_cookie(monkeypatch):
    _use(monkeypatch)
    assert auth.check_passcode("1.1.1.1", "open-sesame-42")
    assert auth.cookie_valid(auth.make_cookie())


def test_forged_or_expired_cookie_rejected(monkeypatch):
    _use(monkeypatch)
    assert not auth.cookie_valid("9999999999.deadbeef")
    assert not auth.cookie_valid(None)
    expires = str(int(time.time()) - 10)
    import hashlib, hmac
    sig = hmac.new(auth._key(), expires.encode(), hashlib.sha256).hexdigest()
    assert not auth.cookie_valid(f"{expires}.{sig}")


def test_changing_passcode_logs_everyone_out(monkeypatch):
    _use(monkeypatch)
    cookie = auth.make_cookie()
    _use(monkeypatch, passcode="new-passcode-99")
    assert not auth.cookie_valid(cookie)


def test_lockout_after_five_wrong_attempts(monkeypatch):
    _use(monkeypatch)
    for _ in range(5):
        assert not auth.check_passcode("2.2.2.2", "guess")
    assert auth.locked_out("2.2.2.2")
    assert not auth.locked_out("3.3.3.3")  # other IPs unaffected
