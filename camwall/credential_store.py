"""Opt-in recorder credential persistence through the operating system vault.

Passwords never enter CamWall profile JSON, Git, logs or command-line
arguments. No plaintext fallback: unsupported/unavailable backends fail closed.
"""
from __future__ import annotations

import json

SERVICE = "CamWall NVR Credentials"


class CredentialUnavailable(RuntimeError):
    """No usable operating-system credential store is configured."""


def _backend():
    """Allow only platform credential vaults, never plaintext keyring fallbacks."""
    try:
        import keyring
        configured = keyring.get_keyring()
        providers = getattr(configured, "backends", [configured])
        trusted = (
            "keyring.backends.SecretService",
            "keyring.backends.libsecret",
            "keyring.backends.Windows",
            "keyring.backends.macOS",
        )
        for provider in providers:
            if type(provider).__module__.startswith(trusted):
                if provider.priority >= 1:
                    return provider
    except Exception as exc:
        raise CredentialUnavailable("Secure credential storage is unavailable.") from exc
    raise CredentialUnavailable("No supported system credential vault is available.")


def remember(host: str, username: str, password: str) -> None:
    if not host or not username:
        raise ValueError("NVR host and username are required.")
    try:
        _backend().set_password(
            SERVICE, host, json.dumps({"username": username, "password": password})
        )
    except Exception as exc:
        raise CredentialUnavailable("Could not save password in the system vault.") from exc


def recall(host: str) -> tuple[str, str] | None:
    try:
        payload = _backend().get_password(SERVICE, host)
        if payload is None:
            return None
        data = json.loads(payload)
        if not isinstance(data.get("username"), str) or not isinstance(data.get("password"), str):
            return None
        return data["username"], data["password"]
    except Exception as exc:
        raise CredentialUnavailable("Could not unlock the system credential vault.") from exc


def forget(host: str) -> None:
    try:
        # Most backends raise when the entry does not exist; that is safe.
        _backend().delete_password(SERVICE, host)
    except Exception as exc:
        if exc.__class__.__name__ != "PasswordDeleteError":
            raise CredentialUnavailable("Could not delete stored credentials.") from exc
