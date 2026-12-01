from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

from .apply import apply_proposal
from .config import CRM_BASE_URL, CRM_TOKEN, ROOT
from .crm_client import CrmClient, CrmError
from .pipeline import refresh
from .render import crm_account_page, crm_search_page, decision_log_page, page, proposal_page, queue_page
from .store import connect, counts, decide, get_proposal, latest_run, list_proposals, reopen

LOCK = threading.Lock()
STATIC = ROOT / "static" / "app.css"


def _client() -> CrmClient:
    return CrmClient(CRM_BASE_URL, CRM_TOKEN)


def review_gate(form: dict) -> str | None:
    """A decision is valid only when a named person confirms they read the evidence."""
    reviewer = (form.get("reviewer") or [""])[0].strip()
    reviewed = (form.get("reviewed") or [""])[0]
    action = (form.get("action") or [""])[0]
    if action not in {"approve", "reject"}:
        return "Choose approve or reject."
    if not reviewer:
        return "Enter your name. A person has to own this decision."
    if reviewed != "yes":
        return "Confirm that you reviewed the evidence before approving or rejecting."
    return None


def _reviewer_cookie(value: str) -> str:
    return f"reviewer={quote(value)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"


def _unwrap_account(payload: dict) -> dict:
    if payload.get("account_id"):
        return payload
    data = payload.get("data")
    if isinstance(data, dict):
        return data
    return payload


class Handler(BaseHTTPRequestHandler):
    server_version = "BellhavenReview/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print("[review]", fmt % args)

    def _send(self, status: int, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str, extra_headers: dict | None = None) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _saved_reviewer(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            part = part.strip()
            if part.startswith("reviewer="):
                return unquote(part.split("=", 1)[1])
        return ""

    def _form(self) -> dict[str, list[str]]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode() if length else ""
        return parse_qs(raw)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        try:
            if path == "/static/app.css":
                self._send(200, STATIC.read_text(), "text/css; charset=utf-8")
                return
            with connect() as conn:
                tallies = counts(conn)
                if path == "/":
                    status = (query.get("status") or ["pending"])[0]
                    kind = (query.get("class") or [""])[0]
                    rows = list_proposals(conn, status=status, classification=kind)
                    run = latest_run(conn)
                    error = (query.get("error") or [""])[0]
                    self._send(200, queue_page(rows, tallies, status, kind, run, error))
                    return
                if path == "/decisions":
                    decided = []
                    for status in ("approved", "rejected", "error"):
                        decided.extend(list_proposals(conn, status=status))
                    decided.sort(key=lambda row: row.get("decided_at") or "", reverse=True)
                    self._send(200, decision_log_page(decided, tallies))
                    return
                if path.startswith("/p/"):
                    row = get_proposal(conn, path.split("/", 2)[2])
                    if row is None:
                        self._send(404, page("Missing", "<p>That proposal is not in the queue.</p>", tallies))
                        return
                    self._send(
                        200,
                        proposal_page(
                            row,
                            tallies,
                            reviewer_name=self._saved_reviewer(),
                            review_error=(query.get("error") or [""])[0],
                        ),
                    )
                    return
                if path == "/crm":
                    q = (query.get("q") or [""])[0]
                    payload = None
                    error = ""
                    if q:
                        try:
                            payload = _client().search_accounts(q)
                        except CrmError as exc:
                            error = str(exc)
                    self._send(200, crm_search_page(q, payload, error, tallies))
                    return
                if path.startswith("/crm/"):
                    account_id = path.split("/", 2)[2]
                    client = _client()
                    account = _unwrap_account(client.get_account(account_id))
                    contacts = client.contacts_for(account_id)
                    self._send(200, crm_account_page(account, contacts, tallies))
                    return
            self._send(404, page("Not found", "<p>That page is not part of the review app.</p>"))
        except Exception as exc:  # noqa: BLE001
            self._send(500, page("Error", f"<div class='banner bad'>{_html(exc)}</div>"))

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        form = self._form()
        note = (form.get("note") or [""])[0].strip()
        reviewer = (form.get("reviewer") or [""])[0].strip()
        try:
            if path == "/run":
                with LOCK:
                    refresh()
                self._redirect("/")
                return
            if path.startswith("/p/") and path.endswith("/void"):
                fp = path[len("/p/") : -len("/void")].strip("/")
                self._void(fp, note, reviewer)
                return
            if path.startswith("/p/") and path.endswith("/decide"):
                fp = path[len("/p/") : -len("/decide")].strip("/")
                self._decide(fp, form, note, reviewer)
                return
            if path.startswith("/p/") and (path.endswith("/approve") or path.endswith("/reject")):
                fp = path.split("/")[2]
                self._redirect(
                    f"/p/{fp}?error=" + _quote("Use the human review form. A name and a confirmation are required.")
                )
                return
        except Exception as exc:  # noqa: BLE001
            self._redirect("/?error=" + _quote(str(exc)))
            return
        self._send(404, page("Not found", "<p>Unknown action.</p>"))

    def _void(self, fp: str, note: str, reviewer: str) -> None:
        cookie = {"Set-Cookie": _reviewer_cookie(reviewer)} if reviewer else None
        if not reviewer:
            self._redirect(f"/p/{fp}?error=" + _quote("Enter your name to void this rejection."), cookie)
            return
        with LOCK:
            with connect() as conn:
                opened = reopen(conn, fp, reviewer, note)
        if not opened:
            self._redirect(f"/p/{fp}?error=" + _quote("Only a rejected proposal can be voided."), cookie)
            return
        self._redirect(f"/p/{fp}", cookie)

    def _decide(self, fp: str, form: dict, note: str, reviewer: str) -> None:
        cookie = {"Set-Cookie": _reviewer_cookie(reviewer)} if reviewer else None
        problem = review_gate(form)
        if problem:
            self._redirect(f"/p/{fp}?error=" + _quote(problem), cookie)
            return
        status = "approved" if form.get("action", [""])[0] == "approve" else "rejected"
        with LOCK:
            with connect() as conn:
                row = get_proposal(conn, fp)
            if row is None:
                self._redirect("/?error=" + _quote("Proposal not found"))
                return
            if row["status"] == "rejected" or (row["status"] == "approved" and status != "approved"):
                self._redirect(f"/p/{fp}")
                return
            if row["status"] == "approved":
                self._redirect(f"/p/{fp}")
                return
            if status == "rejected":
                with connect() as conn:
                    decide(conn, fp, "rejected", note, [], reviewer)
                self._redirect(f"/p/{fp}", cookie)
                return
            try:
                log = apply_proposal(_client(), row["payload"])
            except Exception as exc:  # noqa: BLE001
                with connect() as conn:
                    decide(conn, fp, "error", note, [{"error": str(exc)}], reviewer)
                self._redirect(f"/p/{fp}", cookie)
                return
            with connect() as conn:
                decide(conn, fp, "approved", note, log, reviewer)
        self._redirect(f"/p/{fp}", cookie)


def _html(exc: Exception) -> str:
    import html as html_lib

    return html_lib.escape(str(exc))


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(value[:500])


def main() -> None:
    import os

    port = int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Review app at http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
