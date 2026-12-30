from datetime import UTC, datetime
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from amka.application.identity import AcknowledgeInput, PrivacyPolicy
from amka.infrastructure.auth.tokens import AuthSettings, InvalidToken, TokenVerifier


@pytest.fixture(scope="module")
def token_env():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    public.update(kid="trusted", alg="RS256", use="sig")
    cfg = AuthSettings(
        "https://identity.example.test",
        "amka-api",
        "https://identity.example.test/keys",
    )
    verifier = TokenVerifier(cfg, lambda: [public])

    def sign(changes=None, *, headers=None, signing_key=key):
        now = int(datetime.now(UTC).timestamp())
        claims = {
            "iss": cfg.issuer,
            "aud": cfg.audience,
            "sub": "external-subject",
            "iat": now,
            "exp": now + 300,
            "sid": uuid4().hex,
        }
        claims.update(changes or {})
        return jwt.encode(
            claims,
            signing_key,
            algorithm="RS256",
            headers=headers or {"typ": "at+jwt", "kid": "trusted"},
        )

    return verifier, sign


def test_verified_identity_uses_issuer_and_subject_not_email(token_env):
    verifier, sign = token_env
    principal = verifier.verify(
        sign(
            {
                "email": "fake@example.test",
                "sub": "external-subject",
                "sid": "session-1",
            }
        )
    )
    assert (principal.issuer, principal.subject, principal.session_ref) == (
        "https://identity.example.test",
        "external-subject",
        "session-1",
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "https://attacker.example.test"},
        {"aud": "another-client"},
        {"exp": 1},
        {"sub": ""},
        {"sid": ""},
        {"sid": 1},
        {"iat": "1"},
        {"exp": 9999999999},
        {"is_anonymous": True},
        {"nbf": 9999999999},
    ],
)
def test_rejects_invalid_claims(token_env, changes):
    verifier, sign = token_env
    with pytest.raises(InvalidToken):
        verifier.verify(sign(changes))


@pytest.mark.parametrize(
    "header",
    [
        {"typ": "JWT", "kid": "trusted"},
        {"typ": "at+jwt", "kid": "unknown"},
        {"typ": "at+jwt", "kid": "trusted", "jku": "https://attacker.example.test"},
    ],
)
def test_rejects_token_substitution_and_untrusted_key_headers(token_env, header):
    verifier, sign = token_env
    with pytest.raises(InvalidToken):
        verifier.verify(sign(headers=header))


def test_rejects_forgery_and_symmetric_algorithm(token_env):
    verifier, sign = token_env
    attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(InvalidToken):
        verifier.verify(sign(signing_key=attacker))
    forged = jwt.encode(
        {"sub": "external-subject"},
        "x" * 64,
        algorithm="HS256",
        headers={"typ": "at+jwt", "kid": "trusted"},
    )
    with pytest.raises(InvalidToken):
        verifier.verify(forged)


def test_privacy_policy_and_explicit_acknowledgement():
    for url in ("http://example.test/privacy", "https://example.test/privacy?x=1"):
        with pytest.raises(ValueError):
            PrivacyPolicy("1", url, True)
    with pytest.raises(ValueError):
        PrivacyPolicy("draft-1", "https://example.test/privacy", True)
    for value in (False, 1, "true"):
        with pytest.raises(ValueError):
            AcknowledgeInput(notice_version="1", acknowledged=value)
