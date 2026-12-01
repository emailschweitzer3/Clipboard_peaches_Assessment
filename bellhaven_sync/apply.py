from __future__ import annotations

from .crm_client import CrmClient, record_id
from .normalize import norm_street


def resolve(value, refs: dict):
    if isinstance(value, dict) and set(value) == {"$ref"}:
        return refs[value["$ref"]]
    if isinstance(value, dict):
        return {key: resolve(inner, refs) for key, inner in value.items()}
    if isinstance(value, list):
        return [resolve(inner, refs) for inner in value]
    return value


def _blank_account(account_id: str, fields: dict, parent_name: str = "") -> dict:
    return {
        "account_id": account_id,
        "name": fields.get("name") or "",
        "parent_id": fields.get("parent_id") or "",
        "parent_name": parent_name,
        "billing_street": fields.get("billing_street") or "",
        "billing_city": fields.get("billing_city") or "",
        "billing_state": fields.get("billing_state") or "",
        "billing_zip": fields.get("billing_zip") or "",
        "care_type": fields.get("care_type") or "",
        "status": fields.get("status") or "Active",
        "phone": fields.get("phone") or "",
        "lifetime_revenue": 0,
        "outstanding_ar": 0,
        "chow_current_account": fields.get("chow_current_account") or "",
        "duplicate_of_account": fields.get("duplicate_of_account") or "",
        "note": fields.get("note") or "",
        "created_by_candidate": True,
    }


def _parent_name(accounts: list[dict], parent_id: str) -> str:
    for account in accounts:
        if account.get("account_id") == parent_id:
            return account.get("name") or ""
    return ""


def _find_existing(accounts: list[dict], fields: dict) -> dict | None:
    street = norm_street(fields.get("billing_street"))
    city = (fields.get("billing_city") or "").strip().lower()
    state = (fields.get("billing_state") or "").upper()
    for account in accounts:
        if (account.get("name") or "") != (fields.get("name") or ""):
            continue
        if (account.get("parent_id") or "") != (fields.get("parent_id") or ""):
            continue
        if (account.get("billing_state") or "").upper() != state:
            continue
        if (account.get("billing_city") or "").strip().lower() != city:
            continue
        if norm_street(account.get("billing_street")) != street:
            continue
        return account
    return None


def simulate(accounts: list[dict], contacts: list[dict], proposals: list[dict]) -> tuple[list[dict], list[dict]]:
    """Apply proposal operations to in-memory copies. Used to prove a second pass is empty."""
    accounts = [dict(account) for account in accounts]
    contacts = [dict(contact) for contact in contacts]
    by_id = {account["account_id"]: account for account in accounts}
    sequence = 0
    refs: dict[str, str] = {}
    for proposal in proposals:
        for operation in proposal["operations"]:
            if operation["op"] == "create_account":
                fields = resolve(operation["fields"], refs)
                existing = _find_existing(accounts, fields)
                if existing:
                    refs[operation["ref"]] = existing["account_id"]
                    continue
                sequence += 1
                new_id = f"SIM{sequence:04d}"
                refs[operation["ref"]] = new_id
                record = _blank_account(new_id, fields, _parent_name(accounts, fields.get("parent_id") or ""))
                accounts.append(record)
                by_id[new_id] = record
            elif operation["op"] == "patch_account":
                fields = resolve(operation["fields"], refs)
                account_id = operation.get("account_id") or refs[operation["account_ref"]]
                by_id[account_id].update(fields)
                if "parent_id" in fields:
                    by_id[account_id]["parent_name"] = _parent_name(accounts, fields["parent_id"])
            elif operation["op"] == "create_contact":
                fields = resolve(operation["fields"], refs)
                account_id = fields.get("account_id") or operation.get("account_id") or ""
                if any(
                    contact.get("account_id") == account_id
                    and (contact.get("name") or "").lower() == (fields.get("name") or "").lower()
                    for contact in contacts
                ):
                    continue
                contacts.append(
                    {
                        "contact_id": f"SIMC{len(contacts)+1}",
                        "account_id": account_id,
                        "name": fields.get("name") or "",
                        "title": fields.get("title") or "",
                        "email": fields.get("email") or "",
                        "phone": fields.get("phone") or "",
                        "is_active": True,
                    }
                )
    return accounts, contacts


def apply_proposal(client: CrmClient, proposal: dict) -> list[dict]:
    """Write one approved proposal. Creates are reused if a previous attempt already landed."""
    log: list[dict] = []
    refs: dict[str, str] = {}
    accounts = client.list_accounts()
    for operation in proposal["operations"]:
        if operation["op"] == "create_account":
            fields = resolve(operation["fields"], refs)
            existing = _find_existing(accounts, fields)
            if existing:
                refs[operation["ref"]] = existing["account_id"]
                log.append({"op": "create_account", "reused": existing["account_id"], "name": fields.get("name")})
                continue
            created = client.create_account(fields)
            new_id = record_id(created, "account_id")
            refs[operation["ref"]] = new_id
            created_row = dict(fields)
            created_row["account_id"] = new_id
            accounts.append(created_row)
            log.append({"op": "create_account", "account_id": new_id, "name": fields.get("name")})
        elif operation["op"] == "patch_account":
            fields = resolve(operation["fields"], refs)
            account_id = operation.get("account_id") or refs[operation["account_ref"]]
            if not fields:
                log.append({"op": "patch_account", "account_id": account_id, "skipped": True})
                continue
            client.patch_account(account_id, fields)
            log.append({"op": "patch_account", "account_id": account_id, "fields": sorted(fields)})
        elif operation["op"] == "create_contact":
            fields = resolve(operation["fields"], refs)
            account_id = fields.get("account_id") or ""
            already = client.contacts_for(account_id)
            if any((contact.get("name") or "").lower() == (fields.get("name") or "").lower() for contact in already):
                log.append({"op": "create_contact", "account_id": account_id, "skipped": fields.get("name")})
                continue
            created = client.create_contact(fields)
            log.append(
                {
                    "op": "create_contact",
                    "account_id": account_id,
                    "contact_id": record_id(created, "contact_id"),
                    "name": fields.get("name"),
                }
            )
        else:
            raise RuntimeError(f"Unknown operation {operation['op']}")
    return log
