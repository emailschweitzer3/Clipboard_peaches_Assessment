from __future__ import annotations

import json
import urllib.error
import urllib.request

from .config import USER_AGENT


class CrmError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


class CrmClient:
    def __init__(self, base_url: str, token: str):
        if not token:
            raise CrmError("CRM_TOKEN is empty. Put it in .env or the environment.")
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode() or "{}"
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise CrmError(f"{method} {path} failed ({exc.code}): {detail}", exc.code, detail) from exc

    def _pages(self, path: str) -> list[dict]:
        rows: list[dict] = []
        page = 1
        total = None
        while page <= 50:
            payload = self._request("GET", f"{path}?page={page}&page_size=100")
            batch = payload.get("data") or []
            total = payload.get("total", total)
            rows.extend(batch)
            if len(batch) < 100 or (total is not None and len(rows) >= total):
                break
            page += 1
        return rows

    def list_accounts(self) -> list[dict]:
        return self._pages("/api/v1/accounts")

    def list_contacts(self) -> list[dict]:
        return self._pages("/api/v1/contacts")

    def get_account(self, account_id: str) -> dict:
        return self._request("GET", f"/api/v1/accounts/{account_id}")

    def search_accounts(self, query: str) -> dict:
        from urllib.parse import urlencode

        return self._request("GET", "/api/v1/accounts?" + urlencode({"q": query, "page_size": 50}))

    def patch_account(self, account_id: str, fields: dict) -> dict:
        return self._request("PATCH", f"/api/v1/accounts/{account_id}", fields)

    def create_account(self, fields: dict) -> dict:
        return self._request("POST", "/api/v1/accounts", fields)

    def create_contact(self, fields: dict) -> dict:
        return self._request("POST", "/api/v1/contacts", fields)

    def contacts_for(self, account_id: str) -> list[dict]:
        from urllib.parse import urlencode

        payload = self._request(
            "GET", "/api/v1/contacts?" + urlencode({"account_id": account_id, "page_size": 100})
        )
        return payload.get("data") or []


def record_id(payload: dict, key: str) -> str:
    if isinstance(payload, dict):
        if payload.get(key):
            return payload[key]
        data = payload.get("data")
        if isinstance(data, dict) and data.get(key):
            return data[key]
    raise CrmError(f"Response did not include {key}: {payload!r}")
