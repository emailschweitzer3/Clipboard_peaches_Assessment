from __future__ import annotations

import html
from urllib.parse import urlencode

from .config import CRM_BASE_URL, CRM_TOKEN


LABELS = {
    "chow": "Change of ownership",
    "create": "New account",
    "needs_fix": "Proposed Account Updates",
    "duplicate": "Account duplicate",
    "divested": "Accounts to Inactivate",
    "pending": "Pending",
    "approved": "Approved",
    "rejected": "Rejected",
    "error": "Write failed",
    "superseded": "Superseded",
}


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def money(value) -> str:
    return f"${(value or 0):,.0f}"


def badge(kind: str) -> str:
    return f'<span class="status {esc(kind)}">{esc(LABELS.get(kind, kind))}</span>'


def page(title: str, body: str, counts: dict | None = None) -> str:
    sandbox = f"{CRM_BASE_URL}/crm/{CRM_TOKEN}/accounts" if CRM_TOKEN else "/crm"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title if title == "Clipboard CRM Review Queue" else title + " — CRM Review Queue")}</title>
  <link rel="stylesheet" href="/static/app.css">
</head>
<body>
<div class="topbar">
  <b>CRM Review Queue</b>
  <span class="ro">Review · writes need approval</span>
  <a href="/">Review queue</a>
  <a href="/decisions">Decision Log</a>
  <a href="/crm">Accounts</a>
  <a href="{esc(sandbox)}">Open sandbox</a>
</div>
<div class="wrap">
{body}
</div>
</body>
</html>"""


def _filters(status: str, classification: str) -> str:
    chips = []
    options = [
        ("pending", "", "Pending"),
        ("pending", "chow", "Ownership changes"),
        ("pending", "create", "New accounts"),
        ("pending", "needs_fix", "Proposed Account Updates"),
        ("pending", "duplicate", "Account duplicates"),
        ("pending", "divested", "Accounts to Inactivate"),
        ("approved", "", "Approved"),
        ("rejected", "", "Rejected"),
        ("error", "", "Errors"),
        ("", "", "Everything"),
    ]
    for st, kind, label in options:
        on = " on" if st == status and kind == classification else ""
        href = "/?" + urlencode({"status": st, "class": kind})
        chips.append(f'<a class="{on.strip()}" href="{esc(href)}">{esc(label)}</a>')
    return '<div class="pager">' + "".join(chips) + "</div>"


def _proposal_card(row: dict) -> str:
    evidence = row["payload"].get("evidence") or {}
    billing = evidence.get("billing") or {}
    extra = ' <span class="status chow">Billing lock</span>' if billing.get("chow_required") else ""
    reviewer = ""
    if row.get("reviewer_name"):
        reviewer = f'<span class="muted">Reviewed by {esc(row["reviewer_name"])}</span>'
    title = row["title"]
    summary = (row["payload"].get("summary") or "").strip()
    blurb = ""
    if ": " in title:
        head, rest = title.split(": ", 1)
        rest_key = rest.rstrip(".").lower()
        sum_key = summary.rstrip(".").lower()
        if not summary or sum_key == rest_key or rest_key in sum_key or sum_key in rest_key:
            title = head
            blurb = f'<span class="muted">{esc(rest.rstrip("."))}</span>'
    if not blurb and summary and summary.rstrip(".").lower() not in title.lower():
        blurb = f'<span class="muted">{esc(summary)}</span>'
    return (
        f'<a class="proposal" href="/p/{esc(row["fingerprint"])}">'
        "<span>"
        f'<strong>{esc(title)}</strong>'
        f"{blurb}"
        f'<span class="pills">{badge(row["status"])}{extra}</span>'
        f"{reviewer}"
        "</span>"
        '<span class="review">Review</span>'
        "</a>"
    )


def queue_page(rows: list[dict], counts: dict, status: str, classification: str, run: dict | None, error: str) -> str:
    parts = [
        "<h1>Clipboard CRM Review Queue</h1>",
        '<p class="lede">Handling data is important but having correct data matters more. We appreciate AI streamlining work but need your final approval to make sure we can trust our work. Please review proposed changes and confirm the change or reject the change and log the reason.</p>',
        '<p class="logrow"><a href="/decisions">Decision Log</a></p>',
        '<form method="post" action="/run" class="searchrow"><button class="secondary" type="submit">Refresh from the website</button>'
        '<span class="muted">A refresh skips rows a person already decided.</span></form>',
    ]
    if error:
        parts.append(f'<div class="banner bad">{esc(error)}</div>')
    parts.append(_filters(status, classification))
    if run:
        summary = run["summary"]
        parts.append(
            f'<p class="muted">Last scrape {esc(run["finished_at"])}: '
            f'{summary.get("location_count", "?")} communities, '
            f'{summary.get("confident_count", "?")} already matched.</p>'
        )
    if not rows:
        parts.append('<p class="muted">Nothing in this view.</p>')
    else:
        grouped: dict[str, list] = {}
        for row in rows:
            grouped.setdefault(row["classification"], []).append(row)
        order = ["chow", "create", "needs_fix", "duplicate", "divested"]
        for kind in order + [key for key in grouped if key not in order]:
            items = grouped.get(kind)
            if not items:
                continue
            cards = "".join(_proposal_card(row) for row in items)
            label = LABELS.get(kind, kind)
            parts.append(
                f'<details class="group" open>'
                f'<summary><span>{esc(label)}</span><span class="count">{len(items)}</span></summary>'
                f"{cards}</details>"
            )
    if run and run["summary"].get("confident"):
        items = "".join(
            f'<li>{esc(item["name"])} <span class="mono">{esc(item["account_id"])}</span></li>'
            for item in run["summary"]["confident"]
        )
        parts.append(f'<details><summary>{len(run["summary"]["confident"])} communities already match</summary><ul class="clean">{items}</ul></details>')
    parts.append(
        '<footer class="note">Approving a row patches or creates CRM records through the API. Rejecting stores the decision locally so tomorrow’s scrape will not ask again.</footer>'
    )
    return page("Clipboard CRM Review Queue", "\n".join(parts), counts)


def _facts(pairs: list[tuple[str, str]]) -> str:
    rows = "".join(
        f'<div class="field"><div class="lbl">{esc(label)}</div><div class="val">{value}</div></div>'
        for label, value in pairs
        if value
    )
    return f'<div class="detailgrid">{rows}</div>'


def _website_card(website: dict | None) -> str:
    if not website:
        return '<section class="panel"><h2>On the website</h2><p class="muted">This community is not on the Bellhaven website.</p></section>'
    care = ", ".join(website.get("care") or [])
    address = f'{website.get("street")}, {website.get("city")}, {website.get("state")} {website.get("zip")}'
    link = f'<a href="{esc(website.get("url"))}">View community page</a>' if website.get("url") else ""
    return (
        '<section class="panel"><h2>On the website</h2>'
        + _facts(
            [
                ("Name", esc(website.get("name"))),
                ("Address", esc(address)),
                ("Care", esc(care)),
                ("Phone", esc(website.get("phone"))),
                ("Administrator", esc(website.get("admin"))),
                ("Source", link),
            ]
        )
        + "</section>"
    )


def _account_card(account: dict) -> str:
    contacts = account.get("contacts") or []
    contact_html = ""
    if contacts:
        contact_html = "<ul>" + "".join(
            f'<li>{esc(contact.get("name"))} <span class="muted">{esc(contact.get("title") or "")}</span> '
            f'<span class="mono">{esc(contact.get("phone") or "")}</span></li>'
            for contact in contacts
        ) + "</ul>"
    else:
        contact_html = '<p class="muted small">No contacts on this account.</p>'
    parent = account.get("parent_name") or "Independent"
    address = ", ".join(
        part
        for part in [
            account.get("billing_street") or "",
            account.get("billing_city") or "",
            " ".join(bit for bit in [account.get("billing_state") or "", account.get("billing_zip") or ""] if bit),
        ]
        if part
    )
    link = f'<a href="/crm/{esc(account.get("account_id"))}">{esc(account.get("name") or account.get("account_id"))}</a>'
    pairs = [
        ("Account", link),
        ("Name", esc(account.get("name"))),
        ("Owner", esc(parent)),
        ("Status", f'<span class="status {esc(account.get("status") or "")}">{esc(account.get("status") or "—")}</span>'),
        ("Address", esc(address)),
        ("Care", esc(account.get("care_type") or "—")),
        ("Phone", esc(account.get("phone") or "—")),
        ("Lifetime revenue", esc(money(account.get("lifetime_revenue")))),
        ("Unpaid balance", esc(money(account.get("outstanding_ar")))),
    ]
    if account.get("chow_current_account"):
        pairs.append(("Linked current account", esc(account.get("chow_current_account"))))
    if account.get("duplicate_of_account"):
        pairs.append(("Copy of", esc(account.get("duplicate_of_account"))))
    if account.get("note"):
        pairs.append(("Note", esc(account.get("note"))))
    title = _ROLE_TITLES.get(account.get("role") or "", "CRM account")
    return f'<section class="panel"><h2>{esc(title)}</h2>' + _facts(pairs) + contact_html + "</section>"


_FIELD_LABELS = {
    "name": "Name",
    "parent_id": "Parent",
    "status": "Status",
    "phone": "Phone",
    "note": "Note",
    "care_type": "Care type",
    "billing_street": "Street",
    "billing_city": "City",
    "billing_state": "State",
    "billing_zip": "ZIP",
    "chow_current_account": "Link to the current account",
    "duplicate_of_account": "Copy of",
}


_ROLE_TITLES = {
    "survivor": "In the CRM today",
    "same address, other record": "Extra account at this address",
    "billing shell, keep parent": "Existing account to leave as-is",
    "duplicate at the same address": "Extra account at this address",
    "billing shell, leave parent unchanged": "Existing account to leave as-is",
    "existing successor at the same address": "Account already at this address",
    "Bellhaven child, no longer listed": "Bellhaven account no longer listed",
    "successor": "Account already at this address",
    "Bellhaven child missing from the website": "Bellhaven account no longer listed",
}


def _account_names(evidence: dict) -> dict:
    names = {"0015QAPLGS3FVYEEEM": "Bellhaven Senior Living"}

    def take(item):
        if not isinstance(item, dict):
            return
        if item.get("account_id") and item.get("name"):
            names[str(item["account_id"])] = str(item["name"])
        if item.get("parent_id") and item.get("parent_name"):
            names[str(item["parent_id"])] = str(item["parent_name"])

    for value in (evidence or {}).values():
        if isinstance(value, list):
            for item in value:
                take(item)
        else:
            take(value)
    return names


def _named(value, names: dict) -> str:
    if isinstance(value, dict) and "$ref" in value:
        return "the new account created in this proposal"
    text = "" if value is None else str(value)
    label = names.get(text)
    if label:
        return f'{esc(label)} <span class="mono">{esc(text)}</span>'
    return esc(text)


def _accounts_by_id(evidence: dict | None) -> dict:
    found = {}
    for account in (evidence or {}).get("crm_accounts") or []:
        if account.get("account_id"):
            found[account["account_id"]] = account
    return found


def _current_value(account: dict | None, key: str, names: dict) -> str:
    if not account:
        return "Blank"
    if key == "parent_id":
        return esc(account.get("parent_name") or "No owner")
    raw = account.get(key)
    if raw in (None, ""):
        return "Blank"
    if key == "duplicate_of_account":
        return esc(names.get(str(raw)) or str(raw))
    if key == "chow_current_account":
        return _named(raw, names)
    text = str(raw)
    if key == "note" and len(text) > 180:
        text = text[:180].rsplit(" ", 1)[0] + "…"
    return esc(text)


def _change_diff(account: dict | None, fields: dict, names: dict) -> str:
    rows = []
    for key, value in fields.items():
        label = esc(_FIELD_LABELS.get(key, key))
        if key == "duplicate_of_account":
            if isinstance(value, dict):
                after = _named(value, names)
            else:
                after = esc(names.get(str(value)) or str(value))
        elif key == "note" and len(str(value)) > 180:
            after = esc(str(value)[:180].rsplit(" ", 1)[0] + "…")
        else:
            after = _named(value, names)
        rows.append(
            '<div class="diff">'
            f'<div><div class="lbl">{label}</div><div class="val">{_current_value(account, key, names)}</div></div>'
            '<div class="arrow">&gt;</div>'
            f'<div><div class="lbl">{label}</div><div class="val">{after}</div></div>'
            "</div>"
        )
    return "".join(rows)


def _change_fields(fields: dict, names: dict) -> str:
    blocks = []
    for key, value in fields.items():
        if key == "note" and len(str(value)) > 180:
            shown = esc(str(value)[:180].rsplit(" ", 1)[0] + "…")
        else:
            shown = _named(value, names)
        blocks.append(
            f'<div class="field"><div class="lbl">{esc(_FIELD_LABELS.get(key, key))}</div>'
            f'<div class="val">{shown}</div></div>'
        )
    return f'<div class="detailgrid">{"".join(blocks)}</div>'


def _operations(operations: list[dict], evidence: dict | None = None) -> str:
    names = _account_names(evidence or {})
    accounts = _accounts_by_id(evidence)
    cards = []
    for index, operation in enumerate(operations, start=1):
        if operation["op"] == "create_account":
            fields = operation["fields"]
            title = f'Create {fields.get("name") or "account"}'
            body = _change_fields(fields, names)
        elif operation["op"] == "patch_account":
            account_id = operation.get("account_id") or ""
            who = names.get(account_id) or account_id or "account"
            title = f"Update {who}"
            body = _change_diff(accounts.get(account_id), operation.get("fields") or {}, names)
        elif operation["op"] == "create_contact":
            fields = operation["fields"]
            title = f'Add contact {fields.get("name") or ""}'
            body = f'<p class="muted">Administrator on {_named(fields.get("account_id"), names)}.</p>'
        else:
            title = operation["op"]
            body = ""
        cards.append(f'<article class="change"><h3>{index}. {esc(title)}</h3>{body}</article>')
    return "".join(cards)


def _near_misses(evidence: dict) -> str:
    blocks = []
    collisions = evidence.get("name_collisions") or []
    if collisions:
        items = "".join(
            f'<li><span class="mono">{esc(item["account_id"])}</span> {esc(item["name"])}, '
            f'{esc(item.get("billing_street"))}, {esc(item.get("billing_city"))} {esc(item.get("billing_state"))} '
            f'<span class="muted">({esc(item.get("parent_name") or "independent")}, name similarity {esc(item.get("name_ratio"))})</span></li>'
            for item in collisions
        )
        blocks.append(f"<h3>Same name, different place</h3><p class='muted small'>These were not matched. The street address does not agree.</p><ul>{items}</ul>")
    same_city = evidence.get("same_city_accounts") or []
    if same_city:
        items = "".join(
            f'<li><span class="mono">{esc(item["account_id"])}</span> {esc(item["name"])}, '
            f'{esc(item.get("billing_street"))} {esc(item.get("billing_zip"))} '
            f'<span class="muted">{esc(item.get("parent_name") or "independent")}</span></li>'
            for item in same_city
        )
        blocks.append(f"<h3>Other CRM accounts in this city</h3><ul>{items}</ul>")
    if not blocks:
        return ""
    return '<article class="card">' + "".join(blocks) + "</article>"


def _log_line(entry) -> str:
    if not isinstance(entry, dict):
        return esc(entry)
    if entry.get("op") == "void":
        prior = entry.get("previous_reviewer") or "a reviewer"
        why = entry.get("note") or ""
        text = f"Voided {prior}'s rejection"
        if why:
            text += f": {why}"
        if entry.get("reviewer"):
            text += f" — {entry['reviewer']}"
        return esc(text)
    if entry.get("error"):
        return esc(entry["error"])
    fields = entry.get("fields") or []
    if isinstance(fields, dict):
        fields = list(fields)
    detail = ", ".join(str(field) for field in fields)
    text = str(entry.get("op") or "write").replace("_", " ")
    account = entry.get("account_id") or ""
    if account:
        text += f" {account}"
    if detail:
        text += f": {detail}"
    return esc(text)


def _admin_info(evidence: dict, apply_log: list | None = None) -> str:
    ranking = evidence.get("survivor_ranking") or []
    parts = []
    if len(ranking) > 1:
        items = "".join(
            f'<li><span class="mono">{esc(item["account_id"])}</span> {esc(item["name"])} '
            f'— score {esc(item["score"])}. {esc("; ".join(item.get("reasons") or []))}</li>'
            for item in ranking
        )
        parts.append(f"<ol>{items}</ol>")
    voids = [entry for entry in (apply_log or []) if isinstance(entry, dict) and entry.get("op") == "void"]
    writes = [entry for entry in (apply_log or []) if entry not in voids]
    if voids:
        items = "".join(f"<li>{_log_line(entry)}</li>" for entry in voids)
        parts.append(f"<h3>Voided rejections</h3><ul>{items}</ul>")
    if writes:
        items = "".join(f"<li>{_log_line(entry)}</li>" for entry in writes)
        parts.append(f"<h3>What the API returned</h3><ul>{items}</ul>")
    if not parts:
        return ""
    return '<section class="card admin-info"><h2>System Admin Info</h2>' + "".join(parts) + "</section>"


def _void_form(row: dict, reviewer_name: str, review_error: str) -> str:
    error = f'<div class="banner bad">{esc(review_error)}</div>' if review_error else ""
    return f'''
    <section class="card review-gate">
      <h2>Void this rejection</h2>
      <p>Nothing was written to the CRM. Voiding puts this proposal back in the queue so it can be reviewed again.</p>
      {error}
      <form method="post" action="/p/{esc(row["fingerprint"])}/void">
        <label for="reviewer">Your name</label>
        <input id="reviewer" name="reviewer" type="text" required autocomplete="name" value="{esc(reviewer_name)}" placeholder="Name of the person voiding the rejection">
        <label for="note">Why this rejection was a mistake (optional)</label>
        <textarea id="note" name="note" rows="3" placeholder="What should be reviewed again"></textarea>
        <div class="actions">
          <button class="secondary" type="submit">Void rejection</button>
        </div>
      </form>
    </section>'''


def _review_form(row: dict, reviewer_name: str, review_error: str) -> str:
    error = f'<div class="banner bad">{esc(review_error)}</div>' if review_error else ""
    return f'''
    <section class="card review-gate" id="human-review">
      <h2>Personal Sign off</h2>
      <p>Nothing is saved until you confirm or reject this change. Your name is stored with the decision.</p>
      {error}
      <form method="post" action="/p/{esc(row["fingerprint"])}/decide">
        <label for="reviewer">Your name</label>
        <input id="reviewer" name="reviewer" type="text" required autocomplete="name" value="{esc(reviewer_name)}" placeholder="Name of the person reviewing">
        <label class="check" for="reviewed">
          <input id="reviewed" name="reviewed" type="checkbox" value="yes" required>
          I reviewed the website listing, the CRM account, and the revenue and unpaid balance.
        </label>
        <label for="note">Note for the decision log (optional)</label>
        <textarea id="note" name="note" rows="3" placeholder="Why you are approving or rejecting"></textarea>
        <div class="actions">
          <button type="submit" name="action" value="approve">Approve and write to the CRM</button>
          <button class="danger" type="submit" name="action" value="reject">Reject — do not write</button>
        </div>
      </form>
    </section>'''


def _and(bits: list[str]) -> str:
    if not bits:
        return ""
    if len(bits) == 1:
        return bits[0]
    return ", ".join(bits[:-1]) + " and " + bits[-1]


def _headline(title: str) -> str:
    if ": " in title:
        return title.split(": ", 1)[0]
    for prefix in ("Change of ownership for ", "Create ", "Mark ", "Point ", "Retire "):
        if title.startswith(prefix):
            rest = title[len(prefix):]
            if prefix == "Point ":
                return rest.split(" at its successor", 1)[0]
            if prefix == "Retire ":
                return rest.split(" in favor of ", 1)[0]
            if prefix == "Mark " and rest.lower().endswith(" inactive"):
                return rest[: -len(" inactive")]
            return rest
    return title


def _change_bits(fields: dict, current_name: str = "") -> list[str]:
    bits = []
    if "parent_id" in fields:
        bits.append("move it under Bellhaven")
    if "name" in fields:
        new_name = fields["name"]
        if current_name and current_name != new_name:
            bits.append(f"rename it from “{current_name}” to “{new_name}”")
        else:
            bits.append(f"rename it to {new_name}")
    if any(key.startswith("billing_") for key in fields):
        bits.append("correct the address")
    if "phone" in fields:
        bits.append(f"set the phone to {fields['phone']}")
    if "care_type" in fields:
        bits.append(f"set the care type to {fields['care_type']}")
    if "note" in fields:
        bits.append("note the additional care offering")
    return bits


def _recommendation(payload: dict) -> str:
    evidence = payload.get("evidence") or {}
    website = evidence.get("website") or {}
    accounts = evidence.get("crm_accounts") or []
    primary = accounts[0] if accounts else {}
    place = website.get("name") or primary.get("name") or "this community"
    kind = payload.get("classification")
    ops = payload.get("operations") or []
    patches = [op for op in ops if op.get("op") == "patch_account"]
    contacts = [op["fields"].get("name") for op in ops if op.get("op") == "create_contact" and op.get("fields", {}).get("name")]
    primary_id = primary.get("account_id")
    main = next((op for op in patches if op.get("account_id") == primary_id), None)
    copies = [op for op in patches if op is not main and (op.get("fields") or {}).get("status") == "Inactive"]
    sentences = []
    if kind == "create":
        street = website.get("street") or "this address"
        city = website.get("city") or ""
        where = f"{street}, {city}".strip(", ")
        sentences.append(f"The CRM has no account at {where}. Open a new Bellhaven account for {place}.")
    elif kind == "chow" and any(op.get("op") == "create_account" for op in ops):
        owner = primary.get("parent_name") or "its current owner"
        sentences.append(
            f"Leave {primary.get('name') or 'the existing account'} with {owner}. "
            f"It has {money(primary.get('lifetime_revenue'))} in lifetime revenue and "
            f"{money(primary.get('outstanding_ar'))} still unpaid, so its owner should not change."
        )
        sentences.append(f"Open a new Bellhaven account for {place}, and link the old account to the new one.")
    elif kind == "chow":
        other = accounts[1] if len(accounts) > 1 else {}
        target = other.get("name") or "the account already at this address"
        sentences.append(
            f"Leave {primary.get('name') or 'this account'} with {primary.get('parent_name') or 'its current owner'}. "
            f"It has revenue and an unpaid balance, so do not change its owner, name, or address. Point it at {target}."
        )
    elif kind == "divested":
        sentences.append(
            f"{place} is no longer on the Bellhaven website, and no other account uses this address. "
            "Mark it Inactive and leave the owner unchanged so the history stays."
        )
    elif kind == "duplicate":
        if primary.get("role") == "survivor":
            copy = accounts[1] if len(accounts) > 1 else {}
            kept = primary.get("billing_street") or primary.get("name") or place
            extra = copy.get("billing_street") or copy.get("name") or "the same address"
            sentences.append(
                f"A second {primary.get('name') or place} account at {extra} is a copy. "
                f"Mark that extra account Inactive and keep the one at {kept}."
            )
        else:
            other = accounts[1] if len(accounts) > 1 else {}
            sentences.append(
                f"{place} is a copy of {other.get('name') or 'the account already at this address'}. "
                "Mark it Inactive and point it at that account."
            )
        copies = []
    elif main:
        bits = _change_bits(main.get("fields") or {}, primary.get("name") or "")
        action = _and(bits)
        if action:
            action = action[0].upper() + action[1:]
            sentences.append(f"Keep the existing {place} account. {action}.")
        else:
            sentences.append(f"Keep the existing {place} account and correct it.")
    if copies:
        count = len(copies)
        word = "account" if count == 1 else "accounts"
        verb = "is" if count == 1 else "are"
        pronoun = "it" if count == 1 else "them"
        noun = "a copy" if count == 1 else "copies"
        sentences.append(f"{count} other {word} at this same address {verb} {noun} of this community. Mark {pronoun} Inactive.")
    if contacts:
        sentences.append(f"Add {_and(contacts)} as the administrator.")
    return " ".join(sentences)


def proposal_page(row: dict, counts: dict, reviewer_name: str = "", review_error: str = "") -> str:
    payload = row["payload"]
    evidence = payload.get("evidence") or {}
    billing = evidence.get("billing") or {}
    if billing.get("chow_required"):
        billing_html = (
            f'<div class="banner"><strong>Lifetime revenue {esc(money(billing.get("lifetime_revenue")))} · '
            f'Unpaid balance {esc(money(billing.get("outstanding_ar")))}</strong>'
            "<div>Both are above zero, so the existing account stays with its current owner.</div></div>"
        )
    else:
        billing_html = ""
    accounts = evidence.get("crm_accounts") or []
    primary_html = _account_card(accounts[0]) if accounts else '<section class="panel"><h2>In the CRM today</h2><p class="muted">No account exists for this community yet.</p></section>'
    extra_html = "".join(_account_card(account) for account in accounts[1:])
    who = esc(row.get("reviewer_name") or "a reviewer")
    status_banner = ""
    if row["status"] == "approved":
        status_banner = f'<div class="banner good">Approved by {who}. The writes below were sent to the CRM.</div>'
    elif row["status"] == "rejected":
        status_banner = f'<div class="banner bad">Rejected by {who}. Nothing was written to the CRM. Void the rejection below if it was a mistake.</div>'
    elif row["status"] == "error":
        status_banner = f'<div class="banner bad">The write failed after {who} approved it. Review the evidence again and retry. Creates that already landed will be reused.</div>'
    forms = ""
    saved_name = reviewer_name or row.get("reviewer_name") or ""
    if row["status"] in {"pending", "error"}:
        forms = _review_form(row, saved_name, review_error)
    elif row["status"] == "rejected":
        forms = _void_form(row, reviewer_name, review_error)
    reviewer = ""
    if row.get("reviewer_name") or row.get("reviewer_note"):
        reviewer = (
            f'<p><strong>Reviewed by {esc(row.get("reviewer_name") or "unknown")}.</strong> '
            f'{esc(row.get("reviewer_note") or "")}</p>'
        )
    name = _headline(row["title"])
    advice = _recommendation(payload)
    extras = f'<h2>Other accounts at this address</h2><div class="stack">{extra_html}</div>' if extra_html else ""
    body = f'''
      <div class="crumb"><a href="/">Review queue</a> / {esc(name)}</div>
      <h1>{esc(name)}</h1>
      <p>{badge(payload["classification"])} {badge(row["status"])}</p>
      {status_banner}
      <div class="recommend"><div class="label">What we recommend</div><p>{esc(advice)}</p></div>
      {billing_html}
      <div class="split">
        {_website_card(evidence.get("website"))}
        {primary_html}
      </div>
      {extras}
      {_near_misses(evidence)}
      <h2>If you approve</h2>
      {_operations(payload.get("operations") or [], evidence)}
      {reviewer}
      {forms}
      {_admin_info(evidence, row.get("apply_log") or [])}
    '''
    return page(name, body, counts)


def decision_log_page(rows: list[dict], counts: dict) -> str:
    parts = [
        '<div class="crumb"><a href="/">Clipboard CRM Review Queue</a></div>',
        "<h1>Decision Log</h1>",
        "<p class=\"lede\">Personal sign-offs are stored here with the reviewer’s name and the reason they confirmed or rejected the change.</p>",
    ]
    if not rows:
        parts.append("<p class=\"muted\">No decisions yet. After you confirm or reject a proposed change, it will show up here.</p>")
    else:
        body = []
        for row in rows:
            when = esc(row.get("decided_at") or "")
            reason = esc(row.get("reviewer_note") or "—")
            who = esc(row.get("reviewer_name") or "—")
            body.append(
                "<tr>"
                f"<td>{when}</td>"
                f'<td><a href="/p/{esc(row["fingerprint"])}">{esc(row["title"])}</a></td>'
                f'<td>{badge(row["status"])}</td>'
                f"<td>{who}</td>"
                f"<td>{reason}</td>"
                "</tr>"
            )
        parts.append(
            '<div class="tablebox"><table><thead><tr>'
            "<th>When</th><th>Proposal</th><th>Decision</th><th>Reviewer</th><th>Reason</th>"
            "</tr></thead><tbody>"
            + "".join(body)
            + "</tbody></table></div>"
        )
    return page("Decision Log", "\n".join(parts), counts)


def crm_search_page(query: str, payload: dict | None, error: str, counts: dict) -> str:
    rows = ""
    if payload:
        for account in payload.get("data") or []:
            rows += (
                f'<tr><td><a href="/crm/{esc(account.get("account_id"))}">{esc(account.get("name"))}</a>'
                f'<div class="mono muted">{esc(account.get("account_id"))}</div></td>'
                f'<td>{esc(account.get("parent_name") or "Independent")}</td>'
                f'<td>{esc(account.get("billing_city") or "")} {esc(account.get("billing_state") or "")}</td>'
                f'<td>{esc(account.get("status"))}</td>'
                f'<td>{esc(money(account.get("lifetime_revenue")))} / {esc(money(account.get("outstanding_ar")))}</td></tr>'
            )
    banner = f'<div class="banner bad">{esc(error)}</div>' if error else ""
    body = f'''
      <h1>Accounts</h1>
      <p class="muted">Same records as the Meridian sandbox. This view reads the API. The sandbox itself stays read only.</p>
      {banner}
      <form method="get" action="/crm" class="searchrow">
        <label for="q">Search accounts</label>
        <input id="q" type="text" name="q" value="{esc(query)}" placeholder="Bellhaven, Sandusky, Findlay">
        <div class="actions"><button type="submit">Search</button></div>
      </form>
      <div class="tablebox"><table>
        <thead><tr><th>Account</th><th>Parent</th><th>City</th><th>Status</th><th>Revenue / AR</th></tr></thead>
        <tbody>{rows or '<tr><td colspan="5" class="muted">Search to load accounts.</td></tr>'}</tbody>
      </table></div>
    '''
    return page("Live CRM", body, counts)


def crm_account_page(account: dict, contacts: list[dict], counts: dict) -> str:
    card = _account_card(
        {
            **account,
            "role": account.get("name") or "Account",
            "contacts": contacts,
        }
    )
    body = f'<p class="small"><a href="/crm">Back to search</a></p>{card}'
    return page(account.get("name") or "Account", body, counts)
