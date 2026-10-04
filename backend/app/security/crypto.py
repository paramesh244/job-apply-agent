"""Envelope encryption for per-user secrets (platform sessions, OAuth tokens, channel configs).

Each user gets a random 256-bit data key (DEK). The DEK is stored *wrapped* (AES-GCM encrypted)
by the master key from the environment (`JOBPILOT_MASTER_KEY`). Data is encrypted with the DEK
using AES-GCM, with associated data binding the ciphertext to `user_id:purpose` so a blob can't be
copied to another user's row or reused for another purpose.

Blob layout: version(1) || nonce(12) || ciphertext+tag
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

_VERSION = b"\x01"
_NONCE_LEN = 12
_DEK_AAD = b"jobpilot:dek:v1"


class CryptoError(Exception):
    pass


def decode_master_key(raw: str) -> bytes:
    if not raw:
        raise CryptoError("JOBPILOT_MASTER_KEY is not set")
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError) as e:
        raise CryptoError("JOBPILOT_MASTER_KEY must be urlsafe-base64") from e
    if len(key) != 32:
        raise CryptoError("JOBPILOT_MASTER_KEY must decode to exactly 32 bytes")
    return key


def generate_master_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


class Envelope:
    def __init__(self, master_key: bytes):
        self._master = AESGCM(master_key)

    @classmethod
    def from_settings(cls) -> Envelope:
        return cls(decode_master_key(get_settings().jobpilot_master_key.get_secret_value()))

    # --- data keys ---
    def new_wrapped_dek(self) -> bytes:
        return self._seal(self._master, os.urandom(32), _DEK_AAD)

    def _unwrap(self, wrapped_dek: bytes) -> AESGCM:
        return AESGCM(self._open(self._master, wrapped_dek, _DEK_AAD))

    # --- data ---
    def encrypt(self, wrapped_dek: bytes, plaintext: bytes, *, user_id: str, purpose: str) -> bytes:
        return self._seal(self._unwrap(wrapped_dek), plaintext, _aad(user_id, purpose))

    def decrypt(self, wrapped_dek: bytes, blob: bytes, *, user_id: str, purpose: str) -> bytes:
        return self._open(self._unwrap(wrapped_dek), blob, _aad(user_id, purpose))

    def encrypt_json(self, wrapped_dek: bytes, obj: Any, *, user_id: str, purpose: str) -> bytes:
        return self.encrypt(wrapped_dek, json.dumps(obj).encode(), user_id=user_id, purpose=purpose)

    def decrypt_json(self, wrapped_dek: bytes, blob: bytes, *, user_id: str, purpose: str) -> Any:
        return json.loads(self.decrypt(wrapped_dek, blob, user_id=user_id, purpose=purpose))

    # --- primitives ---
    @staticmethod
    def _seal(aead: AESGCM, plaintext: bytes, aad: bytes) -> bytes:
        nonce = os.urandom(_NONCE_LEN)
        return _VERSION + nonce + aead.encrypt(nonce, plaintext, aad)

    @staticmethod
    def _open(aead: AESGCM, blob: bytes, aad: bytes) -> bytes:
        if len(blob) < 1 + _NONCE_LEN + 16 or blob[:1] != _VERSION:
            raise CryptoError("malformed ciphertext")
        nonce, ct = blob[1 : 1 + _NONCE_LEN], blob[1 + _NONCE_LEN :]
        try:
            return aead.decrypt(nonce, ct, aad)
        except InvalidTag as e:
            raise CryptoError("decryption failed (wrong key, user, or purpose)") from e


def _aad(user_id: str, purpose: str) -> bytes:
    return f"jobpilot:{user_id}:{purpose}".encode()
