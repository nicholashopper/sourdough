# Pattern: Add OIDC / Google / Passkey Human Login

`user_account` already includes an `oidc_sub text UNIQUE` column so you can add SSO without changing tenancy or RLS.

## 1. Add OIDC Settings (`src/sourdough/core/config.py`)

Add `oidc_issuer`, `oidc_client_id`, and `oidc_client_secret` fields to `Settings`, loaded from `OIDC_ISSUER`, `OIDC_CLIENT_ID`, and `OIDC_CLIENT_SECRET`.

## 2. Start the PKCE Flow (`src/sourdough/surfaces/auth_ui.py`)

Generate a PKCE verifier and signed `state` cookie, then redirect the browser to your IdP's authorization endpoint:

```python
import base64, hashlib, secrets
from urllib.parse import urlencode
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from itsdangerous import URLSafeTimedSerializer
from sourdough.core.config import get_settings

router = APIRouter()

def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge

@router.get("/auth/oidc/start")
def oidc_start(workspace_slug: str) -> RedirectResponse:
    s = get_settings()
    state = secrets.token_urlsafe(24)
    verifier, challenge = _pkce_pair()
    cookie_val = URLSafeTimedSerializer(s.session_secret, salt="oidc").dumps(
        {"state": state, "verifier": verifier, "workspace_slug": workspace_slug}
    )
    params = urlencode({
        "client_id": s.oidc_client_id,
        "redirect_uri": f"{s.public_url}/auth/oidc/callback",
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    resp = RedirectResponse(f"{s.oidc_issuer}/authorize?{params}", status_code=302)
    resp.set_cookie("sd_oidc", cookie_val, httponly=True, secure=s.cookie_secure, samesite="lax", max_age=300)
    return resp
```

## 3. Resolve the Account in `core/auth.py` (`system_tx()`)

After exchanging `code` + `verifier` outside any DB transaction and verifying the ID token's `iss`, `aud`, `exp`, and `sub` claims (for example with `authlib` or `pyjwt[crypto]`), bind the user inside `core/auth.py`:

```python
def login_oidc_member(workspace_slug: str, *, oidc_sub: str, email: str | None) -> dict[str, Any]:
    with db.system_tx() as conn:
        ws = conn.execute("SELECT id, slug FROM workspace WHERE slug = %s", (workspace_slug,)).fetchone()
        if ws is None:
            raise not_found("Workspace not found")
        row = conn.execute(
            """SELECT u.id AS user_id, u.display_name, m.role
               FROM user_account u
               JOIN workspace_member m ON m.user_id = u.id
               WHERE m.workspace_id = %s AND (u.oidc_sub = %s OR (u.oidc_sub IS NULL AND u.email = %s))""",
            (ws["id"], oidc_sub, email),
        ).fetchone()
        if row is None:
            raise forbidden("No workspace membership found for this SSO identity")
        conn.execute(
            "UPDATE user_account SET oidc_sub = %s WHERE id = %s AND oidc_sub IS NULL",
            (oidc_sub, row["user_id"]),
        )
        return {"workspace_id": ws["id"], "user_id": row["user_id"], "role": row["role"]}
```

Issue the exact same signed `sourdough_session` cookie returned by `/login`, and keep local passcode auth available behind a dev/test flag so automated tests stay offline.
