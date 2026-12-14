"""DataForSEO credentials stored in the macOS Keychain (via `keyring`), never in files."""
from __future__ import annotations

import getpass

import keyring

SERVICE = "trydecoding-dataforseo"


def set_interactive() -> None:
    login = input("DataForSEO API login (email): ").strip()
    password = getpass.getpass("DataForSEO API password (from dashboard > API Access): ").strip()
    if not login or not password:
        raise SystemExit("Both login and password are required.")
    keyring.set_password(SERVICE, "login", login)
    keyring.set_password(SERVICE, "password", password)
    print("Saved to the macOS Keychain (service 'trydecoding-dataforseo').")


def get() -> tuple[str, str]:
    login = keyring.get_password(SERVICE, "login")
    password = keyring.get_password(SERVICE, "password")
    if not login or not password:
        raise SystemExit("No DataForSEO credentials. Run:  uv run trydecoding creds set")
    return login, password


def delete() -> None:
    for k in ("login", "password"):
        try:
            keyring.delete_password(SERVICE, k)
        except keyring.errors.PasswordDeleteError:
            pass
    print("Removed DataForSEO credentials from the Keychain.")
