"""Dummy app behind Apache + mod_auth_openidc.

Routes (all under /app/):
  /app/                          public. Top page; shows the Keycloak login page in an iframe.
  /app/mypage                    public. My page (passkey list); goes back to /app/ when not logged in.
  /app/protected/login-complete  protected. Loaded inside the iframe after login; notifies the parent.
  /app/protected/action-complete protected. Loaded inside the my page modal iframe after a
                                 Keycloak application initiated action; notifies the parent.
  /app/protected/api/me          protected. Returns the claims passed by mod_auth_openidc as JSON.
  /app/protected/api/passkeys    protected. Returns the user's passkeys from the Keycloak Account
                                 REST API, called with the user's access token.

Authentication is done entirely by mod_auth_openidc. This app only trusts the
OIDC_* headers on /app/protected/*, where mod_auth_openidc scrubs any
client-supplied values before setting its own.
"""

import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC_DIR = Path(__file__).parent / "static"
CLAIM_PREFIX = "OIDC_CLAIM_"
CLAIMS = ["sub", "preferred_username", "name", "email"]
ACCESS_TOKEN_HEADER = "OIDC_access_token"

KEYCLOAK_URL = os.environ.get("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080/auth")
REALM = "demo"
PASSKEY_TYPE = "webauthn-passwordless"

PAGES = {
    "/app/": "index.html",
    "/app/mypage": "mypage.html",
    "/app/protected/login-complete": "login-complete.html",
    "/app/protected/action-complete": "action-complete.html",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "dummy-app"

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/app":
            self._redirect("/app/")
        elif path in PAGES:
            self._send(200, "text/html; charset=utf-8", (STATIC_DIR / PAGES[path]).read_bytes())
        elif path == "/app/protected/api/me":
            self._me()
        elif path == "/app/protected/api/passkeys":
            self._passkeys()
        elif path == "/healthz":
            self._send(200, "text/plain", b"ok")
        else:
            self._send(404, "text/plain", b"not found")

    def _me(self):
        claims = {c: self.headers.get(CLAIM_PREFIX + c) for c in CLAIMS}
        if not claims["sub"]:
            # Should not happen: mod_auth_openidc guards this path.
            self._send(401, "application/json", b'{"error":"unauthenticated"}')
            return
        body = json.dumps({"remote_user": self.headers.get("X-Remote-User"), "claims": claims},
                          ensure_ascii=False)
        self._send(200, "application/json; charset=utf-8", body.encode())

    def _passkeys(self):
        token = self.headers.get(ACCESS_TOKEN_HEADER)
        if not token:
            # Should not happen: mod_auth_openidc guards this path and passes the token.
            self._send(401, "application/json", b'{"error":"unauthenticated"}')
            return
        req = urllib.request.Request(
            f"{KEYCLOAK_URL}/realms/{REALM}/account/credentials?type={PASSKEY_TYPE}",
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                types = json.load(res)
        except (urllib.error.URLError, ValueError) as e:
            print(f"account api error: {e}")
            self._send(502, "application/json", b'{"error":"keycloak_unavailable"}')
            return

        # Response: [{type, userCredentialMetadatas: [{credential: {id, userLabel, createdDate}}]}]
        passkeys = [
            {
                "id": m["credential"]["id"],
                "label": m["credential"].get("userLabel"),
                "createdDate": m["credential"].get("createdDate"),
            }
            for t in types if t.get("type") == PASSKEY_TYPE
            for m in t.get("userCredentialMetadatas") or []
        ]
        body = json.dumps({"passkeys": passkeys}, ensure_ascii=False)
        self._send(200, "application/json; charset=utf-8", body.encode())

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
