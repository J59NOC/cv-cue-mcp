"""Sign in with Google (OpenID Connect authorization code flow)."""

from __future__ import annotations

from urllib.parse import urlencode

import httpx

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_CODE_EXCHANGE = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleSignIn:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri

    def authorization_url(self, state: str) -> str:
        q = urlencode({
            "client_id": self._client_id, "redirect_uri": self._redirect_uri,
            "response_type": "code", "scope": "openid email profile", "state": state, "prompt": "select_account",
        })
        return f"{GOOGLE_AUTH}?{q}"

    async def fetch_profile(self, code: str) -> dict:
        """Exchange the code and return the user's OpenID claims (sub, email, email_verified, name)."""
        async with httpx.AsyncClient(timeout=15) as h:
            tok = (await h.post(GOOGLE_CODE_EXCHANGE, data={
                "code": code, "client_id": self._client_id, "client_secret": self._client_secret,
                "redirect_uri": self._redirect_uri, "grant_type": "authorization_code",
            })).raise_for_status().json()
            return (await h.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {tok['access_token']}"})
                    ).raise_for_status().json()
