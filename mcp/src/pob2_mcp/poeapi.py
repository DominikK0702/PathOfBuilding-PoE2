"""PoE2 character API client."""

from __future__ import annotations

from urllib.parse import quote

import httpx

from .auth import Auth
from .config import API_BASE, REALM, USER_AGENT


class ApiError(Exception):
    pass


class RateLimited(ApiError):
    def __init__(self, retry_after: int):
        super().__init__(f"rate limited by the PoE API, retry in {retry_after} s")
        self.retry_after = retry_after


def _retry_after(resp: httpx.Response) -> int:
    header = resp.headers.get("Retry-After")
    if header and header.strip().isdigit():
        return int(header)
    worst = 0
    for name, value in resp.headers.items():
        if name.lower().startswith("x-rate-limit-") and name.lower().endswith("-state"):
            for rule in value.split(","):
                parts = rule.split(":")
                if len(parts) == 3 and parts[2].isdigit():
                    worst = max(worst, int(parts[2]))
    return worst or 60


class PoeApi:
    def __init__(self, auth: Auth, http: httpx.Client):
        self.auth = auth
        self.http = http

    def _get(self, path: str) -> dict:
        token = None
        for attempt in range(2):
            token = self.auth.access_token() if attempt == 0 else self.auth.refresh(stale_access_token=token)
            try:
                resp = self.http.get(
                    API_BASE + path,
                    headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
                    timeout=30,
                )
            except httpx.HTTPError as e:
                raise ApiError(f"network error talking to the PoE API: {e}") from None
            if resp.status_code == 401 and attempt == 0:
                continue
            if resp.status_code == 429:
                raise RateLimited(_retry_after(resp))
            if resp.status_code == 404:
                raise ApiError("not found (check the character name; the API is case-sensitive)")
            if resp.status_code == 403:
                raise ApiError("access denied (HTTP 403): the login lacks the account:characters scope")
            if resp.status_code != 200:
                raise ApiError(f"PoE API error HTTP {resp.status_code}")
            try:
                return resp.json()
            except ValueError:
                raise ApiError("PoE API returned invalid JSON") from None
        raise ApiError("PoE API rejected the login (HTTP 401) even after refresh; please login again")

    def list_characters(self) -> list[dict]:
        data = self._get(f"/character/{REALM}")
        return [
            {"name": c.get("name"), "class": c.get("class"), "level": c.get("level"), "league": c.get("league")}
            for c in data.get("characters", [])
        ]

    def get_character(self, name: str) -> dict:
        data = self._get(f"/character/{REALM}/{quote(name, safe='')}")
        char = data.get("character")
        if not isinstance(char, dict):
            raise ApiError("PoE API response has no character data")
        return char
