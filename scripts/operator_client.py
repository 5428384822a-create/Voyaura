"""Local operator HTTP client; password file/prompt, ephemeral cookie jar, logout on exit."""

import getpass
from contextlib import contextmanager
from pathlib import Path

import httpx


def add_account_arguments(parser):
    parser.add_argument(
        "--username", help="Operator username; defaults to profile owner"
    )
    parser.add_argument(
        "--password-file",
        type=Path,
        help="Private local password file, never a password argument",
    )


@contextmanager
def operator_client(profile, *, username=None, password_file=None):
    base = "http://127.0.0.1:" + profile["VOYAURA_LOCAL_API_PORT"] + "/api/v1/"
    with httpx.Client(base_url=base, timeout=20, trust_env=False) as client:
        account_mode = profile.get("VOYAURA_AUTH_MODE", "owner") == "accounts"
        signed_in = False
        if account_mode:
            password = (
                password_file.read_text(encoding="utf-8").rstrip("\r\n")
                if password_file
                else getpass.getpass("Local operator password: ")
            )
            response = client.post(
                "auth/login",
                json={
                    "username": username or profile["VOYAURA_AUTH_USERNAME"],
                    "password": password,
                },
            )
            del password
            if response.status_code != 200:
                raise RuntimeError("Operator login failed; no credentials were printed")
            data = response.json()
            client.headers["X-CSRF-Token"] = data["csrf_token"]
            signed_in = True
        else:
            client.headers["Authorization"] = "Bearer " + profile["VOYAURA_AUTH_TOKEN"]
        try:
            yield client
        finally:
            if signed_in:
                try:
                    client.post("auth/logout", json={})
                except httpx.HTTPError:
                    pass  # Session still has bounded expiry; no secret is persisted.
