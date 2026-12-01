from __future__ import annotations

import hashlib
import json

from .config import BELLHAVEN_PARENT_NAME
from .normalize import (
    care_sentence,
    digits,
    is_weak_street,
    map_care,
    name_ratio,
    norm_person,
    norm_street,
    same_text,
    slug_key,
)


def needs_chow(account: dict) -> bool:
    """Billing keeps the old account when it has both revenue history and open AR."""
    return (account.get("lifetime_revenue") or 0) > 0 and (account.get("outstanding_ar") or 0) > 0


def fingerprint(proposal: dict) -> str:
    canonical = {
        "classification": proposal["classification"],
        "subject_key": proposal["subject_key"],
        "operations": proposal["operations"],
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def _pid(account: dict) -> str:
    return (account.get("parent_id") or "").strip()


def _is_parent_record(account: dict) -> bool:
    return "Parent Account" in (account.get("name") or "") and not (account.get("billing_street") or "").strip()


def find_bellhaven_parent(accounts: list[dict]) -> dict:
    matches = [account for account in accounts if account.get("name") == BELLHAVEN_PARENT_NAME]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {BELLHAVEN_PARENT_NAME}, found {len(matches)}")
    return matches[0]


def _contacts_by_account(contacts: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for contact in contacts:
        grouped.setdefault(contact.get("account_id") or "", []).append(contact)
    return grouped


def _has_admin(contacts: list[dict], account_id: str, admin: str) -> bool:
    target = norm_person(admin)
    if not target:
        return True
    for contact in contacts:
        if contact.get("account_id") != account_id:
            continue
        if contact.get("is_active") is False:
            continue
        if norm_person(contact.get("name")) == target:
            return True
    return False


def _strong_matches(location: dict, accounts: list[dict]) -> list[dict]:
    wanted = norm_street(location["street"])
    city = location["city"].strip().lower()
    state = location["state"].upper()
    found = []
    for account in accounts:
        if _is_parent_record(account):
            continue
        if norm_street(account.get("billing_street")) != wanted or not wanted:
            continue
        if (account.get("billing_state") or "").upper() != state:
            continue
        if (account.get("billing_city") or "").strip().lower() != city:
            continue
        found.append(account)
    return found


def _loose_matches(location: dict, accounts: list[dict]) -> list[dict]:
    """Same city and ZIP, nearly the same name, but the CRM only has a PO box."""
    city = location["city"].strip().lower()
    state = location["state"].upper()
    found = []
    for account in accounts:
        if _is_parent_record(account):
            continue
        if (account.get("billing_state") or "").upper() != state:
            continue
        if (account.get("billing_city") or "").strip().lower() != city:
            continue
        if (account.get("billing_zip") or "")[:5] != location["zip"][:5]:
            continue
        if name_ratio(location["name"], account.get("name")) < 0.92:
            continue
        if not is_weak_street(account.get("billing_street")):
            continue
        found.append(account)
    return found


def _name_collisions(location: dict, accounts: list[dict]) -> list[dict]:
    collisions = []
    for account in accounts:
        if _is_parent_record(account):
            continue
        ratio = name_ratio(location["name"], account.get("name"))
        if ratio < 0.9:
            continue
        same_city = (account.get("billing_city") or "").strip().lower() == location["city"].strip().lower()
        same_street = norm_street(account.get("billing_street")) == norm_street(location["street"])
        if same_city and same_street:
            continue
        collisions.append(
            {
                "account_id": account.get("account_id"),
                "name": account.get("name"),
                "billing_street": account.get("billing_street"),
                "billing_city": account.get("billing_city"),
                "billing_state": account.get("billing_state"),
                "billing_zip": account.get("billing_zip"),
                "parent_name": account.get("parent_name") or "",
                "name_ratio": round(ratio, 3),
            }
        )
    collisions.sort(key=lambda item: (-item["name_ratio"], item["account_id"] or ""))
    return collisions


def _score_survivor(account: dict, location: dict, parent_id: str, contacts_by: dict) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    if _pid(account) == parent_id:
        score += 100
        reasons.append("already under Bellhaven")
    elif not _pid(account):
        score += 25
        reasons.append("no parent on file, so it is not filed under a rival operator")
    ratio = name_ratio(location["name"], account.get("name"))
    score += int(ratio * 40)
    reasons.append(f"name similarity {ratio:.2f}")
    if digits(account.get("phone")) and digits(account.get("phone")) == digits(location["phone"]):
        score += 30
        reasons.append("phone matches the website")
    admins = contacts_by.get(account.get("account_id"), [])
    if _has_admin(admins, account.get("account_id"), location["admin"]):
        score += 20
        reasons.append(f"website administrator {location['admin']} is already a contact")
    if (account.get("lifetime_revenue") or 0) > 0:
        score += 5
        reasons.append("has revenue history")
    if account.get("status") == "Active":
        score += 2
    return score, reasons


def _pick_survivor(candidates: list[dict], location: dict, parent_id: str, contacts_by: dict) -> tuple[dict, list[dict]]:
    non_predecessors = [account for account in candidates if not (account.get("chow_current_account") or "").strip()]
    pool = non_predecessors or candidates
    ranked = []
    for account in pool:
        score, reasons = _score_survivor(account, location, parent_id, contacts_by)
        ranked.append({"account_id": account["account_id"], "score": score, "reasons": reasons, "name": account.get("name")})
    ranked.sort(key=lambda item: (-item["score"], item["account_id"]))
    winner_id = ranked[0]["account_id"]
    winner = next(account for account in pool if account["account_id"] == winner_id)
    return winner, ranked


def _field_updates(location: dict, account: dict) -> dict:
    updates: dict = {}
    if not same_text(account.get("name"), location["name"]):
        updates["name"] = location["name"]
    if digits(account.get("phone")) != digits(location["phone"]):
        updates["phone"] = location["phone"]
    if norm_street(account.get("billing_street")) != norm_street(location["street"]):
        updates["billing_street"] = location["street"]
    if (account.get("billing_city") or "").strip().lower() != location["city"].strip().lower():
        updates["billing_city"] = location["city"]
    if (account.get("billing_state") or "").upper() != location["state"].upper():
        updates["billing_state"] = location["state"]
    if (account.get("billing_zip") or "")[:5] != location["zip"][:5]:
        updates["billing_zip"] = location["zip"]
    primary, extras = map_care(location["care"])
    if primary and (account.get("care_type") or "") != primary:
        updates["care_type"] = primary
    if extras:
        sentence = care_sentence(extras)
        current = account.get("note") or ""
        if sentence not in current:
            updates["note"] = (current + " " + sentence).strip()
    return updates


def _duplicate_note(location_name: str) -> str:
    return (
        f"Duplicate community record for {location_name}. Same street address as the surviving account. "
        "Marked Inactive; duplicate_of_account points at the survivor. This API has no merge."
    )


def _duplicate_op(loser: dict, survivor_ref: str | dict, location_name: str) -> dict | None:
    fields: dict = {}
    if loser.get("status") != "Inactive":
        fields["status"] = "Inactive"
    desired_pointer = survivor_ref["$ref"] if isinstance(survivor_ref, dict) else survivor_ref
    current_pointer = (loser.get("duplicate_of_account") or "").strip()
    if not isinstance(survivor_ref, dict) and current_pointer != desired_pointer:
        fields["duplicate_of_account"] = survivor_ref
    elif isinstance(survivor_ref, dict) and not current_pointer:
        fields["duplicate_of_account"] = survivor_ref
    note = _duplicate_note(location_name)
    if (loser.get("note") or "") != note:
        fields["note"] = note
    if not fields:
        return None
    return {"op": "patch_account", "account_id": loser["account_id"], "fields": fields}


def _contact_op(account_target: str | dict, admin: str) -> dict:
    fields = {"name": admin, "title": "Administrator", "account_id": account_target}
    op: dict = {"op": "create_contact", "fields": fields}
    if isinstance(account_target, dict):
        op["account_ref"] = account_target["$ref"]
    else:
        op["account_id"] = account_target
    return op


def _website_snapshot(location: dict) -> dict:
    return {
        "name": location["name"],
        "street": location["street"],
        "city": location["city"],
        "state": location["state"],
        "zip": location["zip"],
        "care": location["care"],
        "phone": location["phone"],
        "admin": location["admin"],
        "url": location.get("url") or "",
        "slug": location["slug"],
    }


def _account_snapshot(account: dict, contacts_by: dict, role: str) -> dict:
    keep = [
        "account_id",
        "name",
        "parent_id",
        "parent_name",
        "billing_street",
        "billing_city",
        "billing_state",
        "billing_zip",
        "care_type",
        "status",
        "phone",
        "lifetime_revenue",
        "outstanding_ar",
        "chow_current_account",
        "duplicate_of_account",
        "note",
    ]
    snapshot = {key: account.get(key) for key in keep}
    snapshot["role"] = role
    snapshot["contacts"] = [
        {
            "contact_id": contact.get("contact_id"),
            "name": contact.get("name"),
            "title": contact.get("title"),
            "phone": contact.get("phone"),
            "email": contact.get("email"),
            "is_active": contact.get("is_active"),
        }
        for contact in contacts_by.get(account.get("account_id"), [])
    ]
    return snapshot


def _billing_block(account: dict, moving_parent: bool) -> dict:
    revenue = account.get("lifetime_revenue") or 0
    ar = account.get("outstanding_ar") or 0
    locked = moving_parent and needs_chow(account)
    if not moving_parent:
        why = "Parent is not changing, so the billing lock does not apply. Revenue and AR stay on this account."
    elif locked:
        why = (
            "Lifetime revenue and outstanding AR are both above zero. The old account stays on its current "
            "parent. A new account is opened under the correct parent, and chow_current_account on the old "
            "account will point at it."
        )
    elif revenue > 0 and ar == 0:
        why = "There is revenue history, but outstanding AR is zero, so the existing account can move to the correct parent."
    else:
        why = "There is no revenue history, or no outstanding AR, so the existing account can move to the correct parent."
    return {"lifetime_revenue": revenue, "outstanding_ar": ar, "chow_required": locked, "why": why}


def _make(
    classification: str,
    subject_key: str,
    title: str,
    summary: str,
    evidence: dict,
    operations: list[dict],
) -> dict:
    return {
        "classification": classification,
        "subject_key": subject_key,
        "title": title,
        "summary": summary,
        "evidence": evidence,
        "operations": operations,
    }


def _create_fields(location: dict, parent_id: str, note: str) -> dict:
    primary, extras = map_care(location["care"])
    if extras:
        sentence = care_sentence(extras)
        note = (note + " " + sentence).strip()
    return {
        "name": location["name"],
        "parent_id": parent_id,
        "status": "Active",
        "care_type": primary,
        "phone": location["phone"],
        "billing_street": location["street"],
        "billing_city": location["city"],
        "billing_state": location["state"],
        "billing_zip": location["zip"],
        "note": note,
    }


def _same_city(location: dict, accounts: list[dict]) -> list[dict]:
    city = location["city"].strip().lower()
    state = location["state"].upper()
    rows = []
    for account in accounts:
        if _is_parent_record(account):
            continue
        if (account.get("billing_state") or "").upper() != state:
            continue
        if (account.get("billing_city") or "").strip().lower() != city:
            continue
        rows.append(
            {
                "account_id": account.get("account_id"),
                "name": account.get("name"),
                "billing_street": account.get("billing_street"),
                "billing_zip": account.get("billing_zip"),
                "parent_name": account.get("parent_name") or "",
                "status": account.get("status"),
            }
        )
    rows.sort(key=lambda item: item["account_id"] or "")
    return rows


def _plan_create(location: dict, parent: dict, accounts: list[dict]) -> dict:
    ref = "create:" + location["slug"]
    note = (
        "Created from the Bellhaven Senior Living website. No CRM account matched this street address in the same city."
    )
    ops = [
        {"op": "create_account", "ref": ref, "fields": _create_fields(location, parent["account_id"], note)},
        _contact_op({"$ref": ref}, location["admin"]),
    ]
    return _make(
        "create",
        location["slug"],
        f"Create {location['name']}",
        f"No CRM account shares {location['street']}, {location['city']}. Open one under Bellhaven.",
        {
            "website": _website_snapshot(location),
            "crm_accounts": [],
            "name_collisions": _name_collisions(location, accounts),
            "same_city_accounts": _same_city(location, accounts),
            "billing": {
                "lifetime_revenue": 0,
                "outstanding_ar": 0,
                "chow_required": False,
                "why": "There is no existing account to preserve. The new account starts with no revenue and no AR.",
            },
            "decision": "Create a Bellhaven child account from the website listing and add the administrator as a contact.",
        },
        ops,
    )


def _plan_chow(location: dict, survivor: dict, others: list[dict], parent: dict, contacts_by: dict) -> dict:
    ref = "create:" + location["slug"]
    revenue = survivor.get("lifetime_revenue") or 0
    ar = survivor.get("outstanding_ar") or 0
    note = (
        f"Change of ownership. This is the current {location['name']} account under Bellhaven Senior Living. "
        f"The prior account {survivor['account_id']} ({survivor.get('name')}, parent {survivor.get('parent_name') or 'none'}) "
        f"was left in place because lifetime revenue is {revenue} and outstanding AR is {ar}."
    )
    ops = [
        {"op": "create_account", "ref": ref, "fields": _create_fields(location, parent["account_id"], note)},
        {
            "op": "patch_account",
            "account_id": survivor["account_id"],
            "fields": {"chow_current_account": {"$ref": ref}},
        },
    ]
    # The administrator belongs on the new current account, even if the billing shell already has them.
    if location.get("admin"):
        ops.append(_contact_op({"$ref": ref}, location["admin"]))
    for other in sorted(others, key=lambda account: account["account_id"]):
        if needs_chow(other):
            continue
        duplicate = _duplicate_op(other, {"$ref": ref}, location["name"])
        if duplicate:
            ops.append(duplicate)
    snapshots = [_account_snapshot(survivor, contacts_by, "billing shell, keep parent")]
    snapshots.extend(_account_snapshot(other, contacts_by, "duplicate at the same address") for other in others)
    return _make(
        "chow",
        location["slug"],
        f"Change of ownership for {location['name']}",
        (
            f"{survivor.get('name')} has ${revenue:,.0f} lifetime revenue and ${ar:,.0f} outstanding AR under "
            f"{survivor.get('parent_name') or 'no parent'}. Leave that account where it is, open the current "
            "Bellhaven account, and link them with chow_current_account."
        ),
        {
            "website": _website_snapshot(location),
            "crm_accounts": snapshots,
            "name_collisions": [],
            "billing": _billing_block(survivor, True),
            "decision": "Do not change the old account's parent, name, status, or address. Only set chow_current_account.",
        },
        ops,
    )


def _plan_matched(
    location: dict,
    survivor: dict,
    others: list[dict],
    parent: dict,
    contacts_by: dict,
    ranked: list[dict],
) -> dict | None:
    parent_id = parent["account_id"]
    moving = _pid(survivor) != parent_id
    if moving and needs_chow(survivor):
        proposal = _plan_chow(location, survivor, others, parent, contacts_by)
        proposal["evidence"]["survivor_ranking"] = ranked
        return proposal
    fields = _field_updates(location, survivor)
    if moving:
        fields["parent_id"] = parent_id
    ops = []
    if fields:
        ops.append({"op": "patch_account", "account_id": survivor["account_id"], "fields": fields})
    for other in sorted(others, key=lambda account: account["account_id"]):
        duplicate = _duplicate_op(other, survivor["account_id"], location["name"])
        if duplicate:
            ops.append(duplicate)
    if ops and not _has_admin(contacts_by.get(survivor["account_id"], []), survivor["account_id"], location["admin"]):
        ops.append(_contact_op(survivor["account_id"], location["admin"]))
    if not ops:
        return None
    if any(op["op"] == "create_account" for op in ops):
        classification = "chow"
    elif fields.get("parent_id") or "name" in fields or "billing_street" in fields or "billing_zip" in fields:
        classification = "needs_fix"
    elif fields:
        classification = "needs_fix"
    else:
        classification = "duplicate"
    bits = []
    if "parent_id" in fields:
        bits.append(f"set the parent to Bellhaven (it is {survivor.get('parent_name') or 'blank'} today)")
    if "name" in fields:
        bits.append(f"rename “{survivor.get('name')}” to “{location['name']}”")
    if "billing_street" in fields or "billing_zip" in fields or "billing_city" in fields:
        bits.append("correct the address")
    if "phone" in fields:
        bits.append("update the phone")
    if "care_type" in fields:
        bits.append("correct the care type")
    if "note" in fields:
        bits.append("record the additional care offering")
    if any(op["fields"].get("duplicate_of_account") or op["fields"].get("status") == "Inactive" for op in ops if op["op"] == "patch_account" and op["account_id"] != survivor["account_id"]):
        extra = len([op for op in ops if op["op"] == "patch_account" and op["account_id"] != survivor["account_id"]])
        bits.append(f"mark {extra} duplicate account{'s' if extra != 1 else ''} Inactive")
    title_action = ", ".join(bits) if bits else "reconcile"
    title = f"{location['name']}: {title_action[0].upper() + title_action[1:]}"
    snapshots = [_account_snapshot(survivor, contacts_by, "survivor")]
    snapshots.extend(_account_snapshot(other, contacts_by, "same address, other record") for other in others)
    return _make(
        classification,
        location["slug"],
        title,
        title_action[0].upper() + title_action[1:] + ".",
        {
            "website": _website_snapshot(location),
            "crm_accounts": snapshots,
            "survivor_ranking": ranked,
            "name_collisions": [],
            "billing": _billing_block(survivor, moving),
            "decision": "Update the surviving account in place. Other records at this exact street and city are duplicates, not a second community.",
        },
        ops,
    )


def _plan_orphan(account: dict, accounts: list[dict], contacts_by: dict) -> dict | None:
    street = norm_street(account.get("billing_street"))
    city = (account.get("billing_city") or "").strip().lower()
    state = (account.get("billing_state") or "").upper()
    siblings = []
    for other in accounts:
        if other.get("account_id") == account.get("account_id") or _is_parent_record(other):
            continue
        if not street or norm_street(other.get("billing_street")) != street:
            continue
        if (other.get("billing_city") or "").strip().lower() != city:
            continue
        if (other.get("billing_state") or "").upper() != state:
            continue
        siblings.append(other)
    if siblings:
        def sibling_score(other: dict) -> tuple:
            different_parent = 1 if _pid(other) and _pid(other) != _pid(account) else 0
            active = 1 if other.get("status") == "Active" else 0
            return (different_parent, active, name_ratio(account.get("name"), other.get("name")))

        successor = max(siblings, key=lambda other: (sibling_score(other), other["account_id"]))
        if needs_chow(account):
            if (account.get("chow_current_account") or "") == successor["account_id"]:
                return None
            revenue = account.get("lifetime_revenue") or 0
            ar = account.get("outstanding_ar") or 0
            return _make(
                "chow",
                "account:" + account["account_id"],
                f"Point {account.get('name')} at its successor without moving the billing account",
                (
                    f"This Bellhaven account is no longer on the website. {successor.get('name')} already occupies "
                    f"the same address under {successor.get('parent_name') or 'another parent'}. Revenue "
                    f"${revenue:,.0f} and AR ${ar:,.0f} mean the old account stays put. A second new account would "
                    "duplicate the successor, so chow_current_account points at the account that already exists."
                ),
                {
                    "website": None,
                    "crm_accounts": [
                        _account_snapshot(account, contacts_by, "billing shell, leave parent unchanged"),
                        _account_snapshot(successor, contacts_by, "existing successor at the same address"),
                    ],
                    "billing": _billing_block(account, True),
                    "decision": (
                        "Set only chow_current_account. Do not change parent, status, name, or address. "
                        "Do not create another facility account."
                    ),
                },
                [
                    {
                        "op": "patch_account",
                        "account_id": account["account_id"],
                        "fields": {"chow_current_account": successor["account_id"]},
                    }
                ],
            )
        if (account.get("duplicate_of_account") or "") == successor["account_id"] and account.get("status") == "Inactive":
            return None
        note = (
            f"No longer the current record for this address. {successor.get('name')} "
            f"({successor['account_id']}) is the surviving account. Marked Inactive. This API has no merge."
        )
        fields = {}
        if account.get("status") != "Inactive":
            fields["status"] = "Inactive"
        if (account.get("duplicate_of_account") or "") != successor["account_id"]:
            fields["duplicate_of_account"] = successor["account_id"]
        if (account.get("note") or "") != note:
            fields["note"] = note
        if not fields:
            return None
        return _make(
            "duplicate",
            "account:" + account["account_id"],
            f"Retire {account.get('name')} in favor of {successor.get('name')}",
            "A Bellhaven child is off the website and another account already covers this street address.",
            {
                "website": None,
                "crm_accounts": [
                    _account_snapshot(account, contacts_by, "Bellhaven child, no longer listed"),
                    _account_snapshot(successor, contacts_by, "successor"),
                ],
                "billing": _billing_block(account, False),
                "decision": "Mark the Bellhaven copy Inactive and point duplicate_of_account at the existing successor. No parent move.",
            },
            [{"op": "patch_account", "account_id": account["account_id"], "fields": fields}],
        )
    note = (
        "No longer listed on the Bellhaven Senior Living website. No other CRM account shares this street "
        "address, so no successor was linked. Marked Inactive. Parent was left unchanged to preserve ownership history."
    )
    fields = {}
    if account.get("status") != "Inactive":
        fields["status"] = "Inactive"
    if (account.get("note") or "") != note:
        fields["note"] = note
    if not fields:
        return None
    return _make(
        "divested",
        "account:" + account["account_id"],
        f"Mark {account.get('name')} inactive",
        "This account sits under Bellhaven, and the website no longer lists the community. Nothing else in the CRM claims the address.",
        {
            "website": None,
            "crm_accounts": [_account_snapshot(account, contacts_by, "Bellhaven child missing from the website")],
            "billing": _billing_block(account, False),
            "decision": "Set status to Inactive and explain why in the note. Leave parent_id alone so the historical owner is still visible. There is no delete in this API.",
        },
        [{"op": "patch_account", "account_id": account["account_id"], "fields": fields}],
    )


def build_plan(locations: list[dict], accounts: list[dict], contacts: list[dict]) -> dict:
    parent = find_bellhaven_parent(accounts)
    contacts_by = _contacts_by_account(contacts)
    proposals: list[dict] = []
    confident: list[dict] = []
    consumed: set[str] = set()

    for raw in locations:
        location = dict(raw)
        location["slug"] = slug_key(location.get("slug") or "")
        location.setdefault("url", "")
        strong = _strong_matches(location, accounts)
        loose: list[dict] = []
        if strong:
            survivor, ranked = _pick_survivor(strong, location, parent["account_id"], contacts_by)
            others = [
                account
                for account in strong
                if account["account_id"] != survivor["account_id"] and not (account.get("chow_current_account") or "").strip()
            ]
            # A billing shell that already points at a successor is not a second live community.
            proposal = _plan_matched(location, survivor, others, parent, contacts_by, ranked)
            consumed.add(survivor["account_id"])
            for other in others:
                consumed.add(other["account_id"])
        else:
            loose = _loose_matches(location, accounts)
            if loose:
                survivor, ranked = _pick_survivor(loose, location, parent["account_id"], contacts_by)
                others = [account for account in loose if account["account_id"] != survivor["account_id"]]
                proposal = _plan_matched(location, survivor, others, parent, contacts_by, ranked)
                consumed.add(survivor["account_id"])
                for other in others:
                    consumed.add(other["account_id"])
            else:
                proposal = _plan_create(location, parent, accounts)
        if proposal:
            if proposal["classification"] == "chow":
                for op in proposal["operations"]:
                    if op["op"] == "patch_account" and "chow_current_account" in op["fields"] and op.get("account_id"):
                        consumed.add(op["account_id"])
            proposals.append(proposal)
        else:
            matched = survivor if strong or loose else None
            confident.append(
                {
                    "slug": location["slug"],
                    "name": location["name"],
                    "account_id": matched["account_id"] if matched else "",
                    "account_name": matched.get("name") if matched else "",
                }
            )

    children = [
        account
        for account in accounts
        if _pid(account) == parent["account_id"] and account["account_id"] != parent["account_id"]
    ]
    for child in sorted(children, key=lambda account: account["account_id"]):
        if child["account_id"] in consumed:
            continue
        orphan = _plan_orphan(child, accounts, contacts_by)
        if orphan:
            proposals.append(orphan)

    proposals.sort(key=lambda item: (item["classification"], item["subject_key"]))
    return {
        "parent": {"account_id": parent["account_id"], "name": parent["name"]},
        "proposals": proposals,
        "confident": confident,
        "location_count": len(locations),
        "account_count": len(accounts),
    }
