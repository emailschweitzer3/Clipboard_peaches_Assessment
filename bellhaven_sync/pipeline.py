from __future__ import annotations

import sys
from datetime import datetime, timezone

from .apply import simulate
from .config import CRM_BASE_URL, CRM_TOKEN
from .crm_client import CrmClient
from .match import build_plan
from .scrape import scrape_locations
from .store import connect, counts, sync_proposals


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def refresh(client: CrmClient | None = None) -> dict:
    started = _now()
    locations = scrape_locations(CRM_BASE_URL)
    crm = client or CrmClient(CRM_BASE_URL, CRM_TOKEN)
    accounts = crm.list_accounts()
    contacts = crm.list_contacts()
    plan = build_plan(locations, accounts, contacts)
    # A second pass over the simulated result should be empty. If it is not, do not
    # queue anything: a proposal that regenerates itself would nag the reviewer forever.
    simulated_accounts, simulated_contacts = simulate(accounts, contacts, plan["proposals"])
    again = build_plan(locations, simulated_accounts, simulated_contacts)
    if again["proposals"]:
        subjects = ", ".join(item["subject_key"] for item in again["proposals"])
        raise RuntimeError(f"Pipeline is not idempotent. Still proposing after a simulated apply: {subjects}")
    summary = {
        "started_at": started,
        "location_count": plan["location_count"],
        "account_count": plan["account_count"],
        "proposal_count": len(plan["proposals"]),
        "confident_count": len(plan["confident"]),
        "by_class": _tally(plan["proposals"]),
        "confident": plan["confident"],
    }
    with connect() as conn:
        sync_stats = sync_proposals(conn, plan["proposals"], summary)
        summary["sync"] = sync_stats
        summary["queue"] = counts(conn)
    return summary


def _tally(proposals: list[dict]) -> dict[str, int]:
    tally: dict[str, int] = {}
    for proposal in proposals:
        tally[proposal["classification"]] = tally.get(proposal["classification"], 0) + 1
    return tally


def main() -> None:
    summary = refresh()
    sync_stats = summary["sync"]
    print(
        f"Scraped {summary['location_count']} communities against {summary['account_count']} accounts. "
        f"{summary['proposal_count']} differences, {summary['confident_count']} already in sync."
    )
    print(
        "Queue: "
        f"{sync_stats['inserted']} new, {sync_stats['updated']} refreshed, "
        f"{sync_stats['skipped_decided']} already decided, {sync_stats['superseded']} superseded."
    )
    for kind, count in sorted(summary["by_class"].items()):
        print(f"  {kind}: {count}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - top-level CLI
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
