"""Each user's OAuth tokens for each MCP server, encrypted at rest.

A refresh token opens the user's Jira or Confluence for as long as it lives, so it is never
written in the clear. Every record is sealed with its own KMS data key (envelope encryption:
KMS Encrypt caps plaintext at 4 KB and an access + refresh token pair can exceed that). The
KMS encryption context names the server and the user, so a record copied under another user's
key does not decrypt.

Records live under bucket-root `mcp/tokens/{server_id}/{user}.json`, where `user` is a hash of
the Cognito username (stable, and the only name the admin routes know): deleting a server is one prefix delete, and keys carry no e-mail address.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from dataclasses import asdict, dataclass
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_log = logging.getLogger(__name__)

TOKENS_PREFIX = "mcp/tokens/"
_PURPOSE = "aipds-mcp-token"


@dataclass
class TokenRecord:
    access_token: str
    refresh_token: str | None
    #: Epoch seconds. The client refreshes a little before it.
    expires_at: float
    scope: str
    connected_at: str
    #: The client and token endpoint the tokens were issued through. Refresh uses these, not
    #: the server record: re-registration or a moved endpoint must not strand a live token.
    client_id: str = ""
    token_endpoint: str = ""
    #: The MCP server URL and the Cognito `sub` the grant belongs to (oauth.usable_record).
    resource: str = ""
    user_sub: str = ""


class Cipher(Protocol):
    def seal(self, plaintext: bytes, context: dict[str, str]) -> dict: ...
    def open(self, sealed: dict, context: dict[str, str]) -> bytes: ...


class TokenStoreUnavailable(Exception):
    """Tokens cannot be stored here (no bucket or no KMS key). Users cannot connect."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class KmsCipher:
    """Envelope encryption with a KMS key: a fresh AES-256 data key per record."""

    def __init__(self, key_id: str, client) -> None:
        self._key_id = key_id
        self._kms = client

    def seal(self, plaintext: bytes, context: dict[str, str]) -> dict:
        dk = self._kms.generate_data_key(KeyId=self._key_id, KeySpec="AES_256",
                                         EncryptionContext=context)
        nonce = os.urandom(12)
        aad = json.dumps(context, sort_keys=True).encode()
        ct = AESGCM(dk["Plaintext"]).encrypt(nonce, plaintext, aad)
        return {"v": 1, "edk": _b64(dk["CiphertextBlob"]), "nonce": _b64(nonce), "ct": _b64(ct)}

    def open(self, sealed: dict, context: dict[str, str]) -> bytes:
        key = self._kms.decrypt(CiphertextBlob=base64.b64decode(sealed["edk"]),
                                EncryptionContext=context, KeyId=self._key_id)["Plaintext"]
        aad = json.dumps(context, sort_keys=True).encode()
        return AESGCM(key).decrypt(base64.b64decode(sealed["nonce"]),
                                   base64.b64decode(sealed["ct"]), aad)


def user_key(username: str) -> str:
    return hashlib.sha256(username.encode("utf-8")).hexdigest()[:32]


class TokenStore:
    """`s3` or `cipher` None: nothing is stored and `put` raises TokenStoreUnavailable."""

    def __init__(self, s3, cipher: Cipher | None) -> None:
        self._s3 = s3
        self._cipher = cipher

    @property
    def available(self) -> bool:
        return self._s3 is not None and self._cipher is not None

    @staticmethod
    def _key(server_id: str, user: str) -> str:
        return f"{TOKENS_PREFIX}{server_id}/{user_key(user)}.json"

    @staticmethod
    def _context(server_id: str, user: str) -> dict[str, str]:
        return {"purpose": _PURPOSE, "server": server_id, "user": user_key(user)}

    async def get(self, server_id: str, user: str) -> TokenRecord | None:
        if self._s3 is None or self._cipher is None:
            return None
        try:
            body = await self._s3.get(self._key(server_id, user))
        except FileNotFoundError:
            return None
        try:
            plain = self._cipher.open(json.loads(body), self._context(server_id, user))
            return TokenRecord(**json.loads(plain))
        except Exception:
            # Undecryptable (wrong key, tampered, rotated away): the user connects again.
            _log.exception("MCP token for server %s unreadable; treating as disconnected", server_id)
            return None

    async def put(self, server_id: str, user: str, record: TokenRecord) -> None:
        if self._s3 is None or self._cipher is None:
            raise TokenStoreUnavailable("MCP token storage needs AIPDS_S3_BUCKET and AIPDS_MCP_KMS_KEY_ID")
        sealed = self._cipher.seal(json.dumps(asdict(record)).encode(),
                                   self._context(server_id, user))
        await self._s3.put(self._key(server_id, user), json.dumps(sealed))

    async def delete(self, server_id: str, user: str) -> None:
        if self._s3 is None:
            return
        await self._s3.delete_prefix(self._key(server_id, user))

    async def delete_server(self, server_id: str) -> int:
        if self._s3 is None:
            return 0
        return await self._s3.delete_prefix(f"{TOKENS_PREFIX}{server_id}/")

    async def delete_user(self, user: str, server_ids: list[str]) -> None:
        """Every token of one user -- when an admin disables or deletes the account."""
        for server_id in server_ids:
            await self.delete(server_id, user)
