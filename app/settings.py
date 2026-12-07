import base64
from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import hmac
import json
import os
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parent.parent
AS_OF = date(2026, 12, 1)
STORES = {"A": "Store A", "B": "Store B", "C": "Store C"}
ACCOUNTANT = "accounts@shreemart.example"
DEMO_SECRET = "lighthouse-local-fixture-secret"
DATA = Path(os.getenv("LIGHTHOUSE_DATA", ROOT / "data")).resolve()


class Denied(ValueError):
    pass


@dataclass(frozen=True)
class Identity:
    user_id: str
    name: str
    role: str
    store_id: str

    @property
    def stores(self):
        return tuple(STORES) if self.role == "owner" else (self.store_id,)

    @property
    def namespace(self):
        return f"{self.user_id}:{self.role}:{self.store_id}"


USERS = {"rao": Identity("rao", "Mrs. Rao", "owner", "ALL")}
USERS.update({
    f"manager-{store.lower()}": Identity(f"manager-{store.lower()}", name, "manager", store)
    for store, name in zip(STORES, ("Anika Shah", "Ravi Patel", "Meera Iyer"))
})


def secret():
    return os.getenv("LIGHTHOUSE_SECRET", DEMO_SECRET)


def validate_deployment():
    if os.getenv("LIGHTHOUSE_MODE") == "production":
        if secret() == DEMO_SECRET or len(secret()) < 32:
            raise RuntimeError("Set LIGHTHOUSE_SECRET to a random value of at least 32 characters.")
        if any(len(login_code(user) or "") < 12 for user in USERS):
            raise RuntimeError("Set a distinct passcode of at least 12 characters for each user.")
        if len({login_code(user) for user in USERS}) != len(USERS):
            raise RuntimeError("Use a different passcode for each sandbox user.")
        if len(os.getenv("LIGHTHOUSE_EVENT_KEY", "")) < 32:
            raise RuntimeError("Set LIGHTHOUSE_EVENT_KEY to a random value of at least 32 characters.")


def login_code(user_id):
    name = "LIGHTHOUSE_CODE_" + user_id.upper().replace("-", "_")
    return os.getenv(name, "demo" if os.getenv("LIGHTHOUSE_MODE") != "production" else None)


def seal(purpose, claims, ttl=3600):
    payload = base64.urlsafe_b64encode(json.dumps(
        {"purpose": purpose, "exp": int(time.time()) + ttl, **claims},
        separators=(",", ":"), sort_keys=True,
    ).encode()).decode()
    signature = hmac.new(secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def unseal(token, purpose):
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, signature):
            values = json.loads(base64.urlsafe_b64decode(payload))
            if values["purpose"] == purpose and values["exp"] >= time.time():
                return values
    except (ValueError, KeyError, AttributeError):
        pass
    raise Denied("A valid signed credential is required. Sign in or request fresh approval.")


def credential(identity, purpose="mcp", ttl=3600, **claims):
    return seal(purpose, {**asdict(identity), **claims}, ttl)


def authenticate(token, purpose="mcp"):
    claims = unseal(token, purpose)
    identity = USERS.get(claims.get("user_id"))
    if not identity or any(claims.get(key) != value for key, value in asdict(identity).items()):
        raise Denied("The signed identity does not match an active sandbox user.")
    return identity


def require_owner(identity):
    if identity.role != "owner":
        raise Denied("This action requires the store owner.")


def scope(identity, stores):
    selected = tuple(dict.fromkeys(stores or identity.stores))
    if not set(selected).issubset(identity.stores):
        raise Denied("Your account does not have access to the requested store.")
    return selected


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()
