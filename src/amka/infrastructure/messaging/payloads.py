"""Short-lived message envelope encryption. No plaintext payloads at rest."""

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class PayloadCipher:
    def __init__(self, key: bytes, key_id: str):
        self._cipher = AESGCM(key)
        self.key_id = key_id

    @staticmethod
    def associated_data(
        message_id, identity_id, generation, business_id, notice_id, consent_id
    ):
        # UUIDs are fixed-width; use structured, domain-separated authenticated context.
        return (
            "amka:inbound:v1:"
            + ":".join(
                map(
                    str,
                    (
                        message_id,
                        identity_id,
                        generation,
                        business_id,
                        notice_id,
                        consent_id,
                    ),
                )
            )
        ).encode()

    def encrypt(self, body: str, aad: bytes):
        nonce = os.urandom(12)
        return nonce + self._cipher.encrypt(nonce, body.encode("utf-8"), aad)

    def decrypt(self, data: bytes, aad: bytes):
        return self._cipher.decrypt(data[:12], data[12:], aad).decode(
            "utf-8", errors="strict"
        )
