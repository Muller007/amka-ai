"""Fail-closed JWT access-token verification against an explicitly trusted issuer.

No browser identity header, shared JWT signing secret, email or phone establishes an
actor. Provider selection and verified-account enrollment are deployment gates.
"""

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

import jwt


class InvalidToken(Exception):
    pass


class KeyServiceUnavailable(Exception):
    pass


def _https(value):
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Identity URLs must be explicit HTTPS URLs.")


@dataclass(frozen=True)
class AuthSettings:
    issuer: str
    audience: str
    jwks_url: str
    algorithm: str = "RS256"
    session_claim: str = "sid"
    max_token_seconds: int = 900
    profile: str = "oidc"

    def __post_init__(self):
        _https(self.issuer)
        _https(self.jwks_url)
        if (
            not self.audience.strip()
            or len(self.issuer) > 512
            or self.algorithm not in ("RS256", "ES256")
            or self.session_claim not in ("sid", "session_id")
            or not 60 <= self.max_token_seconds <= 900
            or self.profile not in ("oidc", "supabase")
        ):
            raise ValueError("Invalid AMKA identity configuration.")
        if self.profile == "supabase":
            issuer = urlsplit(self.issuer)
            if (
                not issuer.hostname.endswith(".supabase.co")
                or issuer.path != "/auth/v1"
                or issuer.port not in (None, 443)
                or self.jwks_url != self.issuer + "/.well-known/jwks.json"
                or self.audience != "authenticated"
                or self.session_claim != "session_id"
            ):
                raise ValueError("Invalid dedicated Supabase identity profile.")

    @classmethod
    def from_environment(cls):
        values = [
            os.getenv(f"AMKA_AUTH_{key}") for key in ("ISSUER", "AUDIENCE", "JWKS_URL")
        ]
        if not any(values):
            return None
        if not all(values):
            raise ValueError("Configure issuer, audience and JWKS URL together.")
        return cls(
            *values,
            algorithm=os.getenv("AMKA_AUTH_ALGORITHM", "RS256"),
            session_claim=os.getenv("AMKA_AUTH_SESSION_CLAIM", "sid"),
            profile=os.getenv("AMKA_AUTH_PROFILE", "oidc"),
        )


@dataclass(frozen=True)
class Principal:
    issuer: str
    subject: str
    session_ref: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class CachedKeys:
    """Bound memory/response size and outbound requests, even for unknown key IDs."""

    def __init__(self, url: str):
        _https(url)
        self.url = url
        self.lock = threading.Lock()
        self.keys = None
        self.until = 0.0

    def __call__(self):
        with self.lock:
            now = time.monotonic()
            if now < self.until:
                if self.keys is None:
                    raise KeyServiceUnavailable()
                return self.keys
            self.keys = None
            self.until = now + 15  # brief retry backoff on provider outage
            try:
                with build_opener(NoRedirect()).open(
                    Request(self.url, headers={"Accept": "application/json"}), timeout=5
                ) as response:
                    data = response.read(262145)
                if len(data) > 262144:
                    raise ValueError
                keys = json.loads(data)["keys"]
                if not isinstance(keys, list) or not 1 <= len(keys) <= 32:
                    raise ValueError
                if not all(isinstance(key, dict) for key in keys):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError):
                raise KeyServiceUnavailable() from None
            self.keys = keys
            self.until = time.monotonic() + 300
            return keys


class TokenVerifier:
    def __init__(self, settings: AuthSettings, keys: Callable | None = None):
        self.settings = settings
        self.keys = keys or CachedKeys(settings.jwks_url)

    def verify(self, token: str) -> Principal:
        s = self.settings
        if not token or len(token) > 8192:
            raise InvalidToken()
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (
                header.get("alg") != s.algorithm
                or header.get("typ", "").lower()
                not in (
                    ("jwt",)
                    if s.profile == "supabase"
                    else ("at+jwt", "application/at+jwt")
                )
                or not isinstance(kid, str)
                or not 1 <= len(kid) <= 128
                or any(k in header for k in ("jku", "x5u", "jwk", "crit"))
            ):
                raise InvalidToken()
            matches = [k for k in self.keys() if k.get("kid") == kid]
            if len(matches) != 1:
                raise InvalidToken()
            key = matches[0]
            if (
                key.get("alg", s.algorithm) != s.algorithm
                or key.get("kty") != ("RSA" if s.algorithm == "RS256" else "EC")
                or key.get("use", "sig") != "sig"
                or "verify" not in key.get("key_ops", ["verify"])
                or "d" in key
            ):
                raise InvalidToken()
            signing_key = jwt.PyJWK.from_dict(key, algorithm=s.algorithm)
            if s.algorithm == "RS256" and signing_key.key.key_size < 2048:
                raise InvalidToken()
            if s.algorithm == "ES256" and signing_key.key.curve.name != "secp256r1":
                raise InvalidToken()
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=[s.algorithm],
                issuer=s.issuer,
                audience=s.audience,
                options={
                    "require": ["iss", "aud", "sub", "iat", "exp", s.session_claim]
                },
                leeway=0,
            )
            if (
                type(claims["iat"]) is not int
                or type(claims["exp"]) is not int
                or not 0 < claims["exp"] - claims["iat"] <= s.max_token_seconds
                or claims.get("is_anonymous") is True
            ):
                raise InvalidToken()
            subject, session_ref = claims["sub"], claims[s.session_claim]
            if not all(
                isinstance(v, str)
                and 1 <= len(v) <= 255
                and v == v.strip()
                and all(c.isprintable() for c in v)
                for v in (subject, session_ref)
            ):
                raise InvalidToken()
            # Only first-party, non-anonymous Supabase access sessions.
            if s.profile == "supabase" and (
                claims["aud"] != "authenticated"
                or claims.get("role") != "authenticated"
                or claims.get("is_anonymous") is not False
                or claims.get("aal") not in ("aal1", "aal2")
                or "client_id" in claims
                or str(UUID(subject)) != subject
                or str(UUID(session_ref)) != session_ref
                or UUID(subject).int == 0
                or UUID(session_ref).int == 0
            ):
                raise InvalidToken()
            return Principal(s.issuer, subject, session_ref)
        except (
            jwt.PyJWTError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            OverflowError,
        ):
            raise InvalidToken() from None
