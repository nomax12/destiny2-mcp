"""One-time Bungie.net OAuth2 login helper for Destiny 2 MCP.

Usage:
    python auth.py                 # Starts local HTTPS callback server & opens browser
    python auth.py --code "<url>"  # Manual fallback: paste the redirected URL or code
"""

from __future__ import annotations

import argparse
import base64
import datetime
import http.server
import ipaddress
import secrets
import ssl
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from destiny2_mcp.config import (
    BUNGIE_BASE_URL,
    BUNGIE_OAUTH_AUTHORIZE_URL,
    BUNGIE_OAUTH_TOKEN_URL,
    CERTS_DIR,
    TOKENS_PATH,
    ensure_data_dirs,
    load_settings,
    save_tokens,
)


def ensure_self_signed_cert() -> tuple[Path, Path]:
    """Generate a local self-signed HTTPS cert for localhost OAuth callback."""
    ensure_data_dirs()
    cert_path = CERTS_DIR / "localhost.crt"
    key_path = CERTS_DIR / "localhost.key"
    if cert_path.exists() and key_path.exists():
        return cert_path, key_path

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=825))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


def extract_code(raw_input: str) -> str:
    """Accept either a raw authorization code or the full callback URL."""
    s = raw_input.strip()
    if "code=" in s:
        parsed = urllib.parse.urlparse(s)
        qs = urllib.parse.parse_qs(parsed.query)
        if "code" in qs and qs["code"]:
            return qs["code"][0]
    return s


def exchange_code_for_tokens(code: str) -> dict:
    settings = load_settings()
    raw = f"{settings.client_id}:{settings.client_secret}".encode("utf-8")
    basic = "Basic " + base64.b64encode(raw).decode("ascii")

    resp = httpx.post(
        BUNGIE_OAUTH_TOKEN_URL,
        headers={
            "Authorization": basic,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "authorization_code",
            "code": code,
        },
        timeout=30.0,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Token exchange failed ({resp.status_code}): {resp.text}")

    tokens = resp.json()
    now = time.time()
    tokens["obtained_at"] = now
    tokens["expires_at"] = now + int(tokens.get("expires_in", 3600))
    if "refresh_expires_in" in tokens:
        tokens["refresh_expires_at"] = now + int(tokens["refresh_expires_in"])
    save_tokens(tokens)
    return tokens


def verify_login(tokens: dict) -> None:
    settings = load_settings()
    resp = httpx.get(
        f"{BUNGIE_BASE_URL}/User/GetMembershipsForCurrentUser/",
        headers={
            "X-API-Key": settings.api_key,
            "Authorization": f"Bearer {tokens['access_token']}",
        },
        timeout=30.0,
    )
    data = resp.json()
    if data.get("ErrorCode", 1) != 1:
        print(f"Warning: token saved, but membership check failed: {data.get('Message')}")
        return

    user = data["Response"].get("bungieNetUser") or {}
    memberships = data["Response"].get("destinyMemberships") or []
    print("\nSuccess! Authenticated with Bungie.net:")
    print(f"  Bungie Name: {user.get('uniqueName') or user.get('displayName')}")
    for m in memberships:
        print(
            f"  Destiny 2 Profile: {m.get('displayName')} "
            f"(membershipType={m.get('membershipType')}, id={m.get('membershipId')})"
        )
    print(f"  Tokens saved to: {TOKENS_PATH}")


def run_local_oauth_flow() -> None:
    settings = load_settings()
    if not settings.api_key or not settings.client_id or not settings.client_secret:
        raise SystemExit(
            "Missing BUNGIE_API_KEY, BUNGIE_CLIENT_ID, or BUNGIE_CLIENT_SECRET in .env.\n"
            "Copy .env.example to .env and fill in your Bungie app credentials first."
        )

    parsed_redirect = urllib.parse.urlparse(settings.redirect_uri)
    host = parsed_redirect.hostname or "localhost"
    port = parsed_redirect.port or 8443
    expected_path = parsed_redirect.path or "/callback"

    state = secrets.token_urlsafe(16)
    auth_url = (
        f"{BUNGIE_OAUTH_AUTHORIZE_URL}"
        f"?client_id={urllib.parse.quote(settings.client_id)}"
        f"&response_type=code"
        f"&state={urllib.parse.quote(state)}"
    )

    # If using a real domain (e.g. https://example.com/d2-callback), open browser
    # and prompt the user to paste the redirected URL from their address bar.
    if host not in ("localhost", "127.0.0.1"):
        print("Opening Bungie.net login in your browser...")
        print(f"If it doesn't open automatically, visit:\n  {auth_url}\n")
        webbrowser.open(auth_url)
        print(
            f"After you approve on Bungie.net, your browser will redirect to:\n"
            f"  {settings.redirect_uri}?code=...&state=...\n"
            "(A 404 or blank page is totally fine — we only need the URL from the address bar.)\n"
        )
        pasted = input("Paste the full redirected URL here: ").strip()
        if not pasted:
            raise SystemExit("Cancelled: no URL pasted.")
        code = extract_code(pasted)
        tokens = exchange_code_for_tokens(code)
        verify_login(tokens)
        return

    captured: dict[str, str | None] = {"code": None, "error": None}
    done_event = threading.Event()

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != expected_path:
                self.send_response(404)
                self.end_headers()
                return

            qs = urllib.parse.parse_qs(parsed.query)
            if "error" in qs:
                captured["error"] = qs["error"][0]
                body = b"<h2>Bungie OAuth Error</h2><p>Check your terminal.</p>"
            elif "code" in qs:
                captured["code"] = qs["code"][0]
                body = (
                    b"<html><body style='font-family:sans-serif;padding:2rem'>"
                    b"<h2>Destiny 2 MCP connected!</h2>"
                    b"<p>You can close this tab and return to your terminal.</p>"
                    b"</body></html>"
                )
            else:
                captured["error"] = "No code returned in callback."
                body = b"<h2>No authorization code found.</h2>"

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done_event.set()

    cert_path, key_path = ensure_self_signed_cert()
    httpd = http.server.HTTPServer((host, port), CallbackHandler)
    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    httpd.socket = ssl_ctx.wrap_socket(httpd.socket, server_side=True)

    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()

    print("Opening Bungie.net login in your browser...")
    print(f"If it doesn't open automatically, visit:\n  {auth_url}\n")
    print(
        "Note: After approving on Bungie.net, your browser will redirect to "
        f"{settings.redirect_uri} and may show a self-signed cert warning.\n"
        "Click 'Advanced -> Continue to localhost' (or copy the redirected URL and run:\n"
        '  python auth.py --code "<paste full URL here>")\n'
    )
    webbrowser.open(auth_url)

    try:
        while not done_event.is_set():
            done_event.wait(timeout=0.5)
    except KeyboardInterrupt:
        httpd.shutdown()
        raise SystemExit("\nCancelled.")

    httpd.shutdown()

    if captured["error"]:
        raise SystemExit(f"OAuth failed: {captured['error']}")
    if not captured["code"]:
        raise SystemExit("OAuth failed: no authorization code received.")

    tokens = exchange_code_for_tokens(captured["code"])
    verify_login(tokens)


def main() -> None:
    parser = argparse.ArgumentParser(description="Authenticate Destiny 2 MCP with Bungie.net")
    parser.add_argument(
        "--code",
        help="Manual fallback: paste the full redirected callback URL or just the code value.",
    )
    args = parser.parse_args()

    if args.code:
        code = extract_code(args.code)
        tokens = exchange_code_for_tokens(code)
        verify_login(tokens)
    else:
        run_local_oauth_flow()


if __name__ == "__main__":
    main()
