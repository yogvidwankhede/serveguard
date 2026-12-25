"""API keys. Only SHA-256 digests are held in memory; comparison is constant time.

Keys are expected to be long random strings (`python -m serveguard keygen`), which is why a
fast unsalted hash is adequate here; it would not be for human-chosen passwords.
"""
import hashlib
import hmac
import json
import secrets


def digest(key):
    return hashlib.sha256(key.encode("utf-8", "surrogateescape")).hexdigest()


def generate_key():
    return "sg-" + secrets.token_urlsafe(32)


def load_keys(path=None, inline=None):
    """Return {client name: key digest}.

    `path` is a JSON file of {name: sha256 hex}. `inline` is "name:key,name:key" (plaintext,
    meant for environment variables injected by a secret manager).
    """
    keys = {}
    if path:
        with open(path) as f:
            for name, value in json.load(f).items():
                if len(value) != 64 or set(value) - set("0123456789abcdef"):
                    raise ValueError(f"key for {name!r} is not a SHA-256 hex digest")
                keys[name] = value
    for item in filter(None, (inline or "").split(",")):
        name, sep, key = item.strip().partition(":")
        if not sep or not name or not key:
            raise ValueError("inline keys must look like name:key,name:key")
        keys[name] = digest(key)
    return keys


def authenticate(keys, header):
    """Client name for an `Authorization: Bearer <key>` header, or None."""
    scheme, _, key = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not key:
        return None
    presented, found = digest(key.strip()), None
    for name, stored in keys.items():  # no early exit
        if hmac.compare_digest(presented, stored):
            found = name
    return found
