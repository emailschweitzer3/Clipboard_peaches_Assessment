from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from bellhaven_sync.apply import simulate
from bellhaven_sync.match import build_plan, fingerprint, needs_chow
from bellhaven_sync.normalize import map_care, norm_street
from bellhaven_sync.review_app import review_gate
from bellhaven_sync.store import connect, get_proposal, list_proposals, reopen, sync_proposals

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load():
    accounts = json.loads((FIXTURES / "accounts.json").read_text())
    contacts = json.loads((FIXTURES / "contacts.json").read_text())
    locations = json.loads((FIXTURES / "locations.json").read_text())
    for location in locations:
        location.setdefault("url", "https://example.test/communities/" + location["slug"].rstrip("/").split("/")[-1])
    return locations, accounts, contacts


def by_subject(plan):
    return {proposal["subject_key"]: proposal for proposal in plan["proposals"]}


def op_fields(proposal, account_id):
    for operation in proposal["operations"]:
        if operation.get("account_id") == account_id and operation["op"] == "patch_account":
            return operation["fields"]
    return None


class NormalizeTests(unittest.TestCase):
    def test_street_abbreviations_and_pike(self):
        self.assertEqual(norm_street("4850 Northwest Sylvania Avenue"), norm_street("4850 NW Sylvania Ave"))
        self.assertEqual(norm_street("3313 Wilmington Pk"), norm_street("3313 Wilmington Pike"))
        self.assertEqual(norm_street("1120 West Main Street"), norm_street("1120 W Main St"))
        self.assertNotEqual(norm_street("PO Box 517"), norm_street("3156 W Prospect Rd"))

    def test_care_mapping(self):
        primary, extras = map_care(["Short-Term Rehabilitation & Nursing"])
        self.assertEqual(primary, "Skilled Nursing")
        self.assertEqual(extras, [])
        primary, extras = map_care(["Assisted Living", "Memory Support"])
        self.assertEqual((primary, extras), ("Assisted Living", ["Memory Care"]))


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.locations, cls.accounts, cls.contacts = load()
        cls.plan = build_plan(cls.locations, cls.accounts, cls.contacts)
        cls.proposals = by_subject(cls.plan)

    def test_coverage(self):
        subjects = set(self.proposals)
        clean = {item["slug"].split("/")[-1] for item in self.plan["confident"]}
        self.assertEqual(
            clean,
            {
                "bellhaven-of-maplewood",
                "bellhaven-of-new-carlisle",
                "bellhaven-of-wooster",
                "bellhaven-terrace-of-akron",
                "bellhaven-of-saline",
                "bellhaven-of-meadville",
                "bellhaven-woods-of-toledo",
                "bellhaven-of-kalamazoo",
                "bellhaven-court-of-altoona",
            },
        )
        self.assertEqual(len(self.plan["locations"] if False else self.plan["confident"]) + len(self.plan["proposals"]), 35 + 3)
        # 35 communities, 9 already clean, 3 Bellhaven orphans that are not on the site.
        self.assertEqual(len(self.plan["proposals"]), 29)
        self.assertTrue(subjects.isdisjoint(clean))

    def test_direct_reparent_when_ar_is_zero(self):
        findlay = self.proposals["bellhaven-meadows-of-findlay"]
        fields = op_fields(findlay, "001UKEFGADQ8YCZ4YM")
        self.assertEqual(fields["parent_id"], "0015QAPLGS3FVYEEEM")
        self.assertNotIn("chow_current_account", fields)
        self.assertIn("Memory Care", fields["note"])
        self.assertGreater(self._account("001UKEFGADQ8YCZ4YM")["lifetime_revenue"], 0)
        self.assertEqual(self._account("001UKEFGADQ8YCZ4YM")["outstanding_ar"], 0)
        self.assertFalse(needs_chow(self._account("001UKEFGADQ8YCZ4YM")))

        lima = op_fields(self.proposals["bellhaven-crossings-of-lima"], "001LGFPBJY4N9MB6KL")
        self.assertEqual(lima["parent_id"], "0015QAPLGS3FVYEEEM")
        self.assertNotIn("status", lima)

        zanesville = op_fields(self.proposals["bellhaven-of-zanesville"], "001H1JMVZWP46D5VUF")
        self.assertEqual(zanesville["parent_id"], "0015QAPLGS3FVYEEEM")
        self.assertEqual(zanesville["name"], "Bellhaven of Zanesville")

    def test_chow_preserves_billing_account(self):
        for slug, old_id in (
            ("bellhaven-of-tiffin", "001U6RW32TY0WSXZZB"),
            ("bellhaven-of-marietta", "001A34WFSUYHCRBLFT"),
        ):
            proposal = self.proposals[slug]
            self.assertEqual(proposal["classification"], "chow")
            old = op_fields(proposal, old_id)
            self.assertEqual(set(old), {"chow_current_account"})
            self.assertEqual(old["chow_current_account"], {"$ref": "create:" + slug})
            creates = [op for op in proposal["operations"] if op["op"] == "create_account"]
            self.assertEqual(len(creates), 1)
            self.assertEqual(creates[0]["fields"]["parent_id"], "0015QAPLGS3FVYEEEM")
            self.assertNotIn("parent_id", old)
            self.assertTrue(needs_chow(self._account(old_id)))

    def test_sandusky_links_existing_successor(self):
        proposal = self.proposals["account:001SXSF4ELF0Z2LGDM"]
        self.assertEqual(proposal["classification"], "chow")
        self.assertEqual(len(proposal["operations"]), 1)
        fields = proposal["operations"][0]["fields"]
        self.assertEqual(fields, {"chow_current_account": "0017JP8Z1UQ763BVK3"})
        shell = self._account("001SXSF4ELF0Z2LGDM")
        self.assertGreater(shell["lifetime_revenue"], 0)
        self.assertGreater(shell["outstanding_ar"], 0)

    def test_divested_without_a_successor(self):
        for account_id, name in (
            ("00116ETS45BL7DTQP7", "Bellhaven Care Center of Alliance"),
            ("0016PVXH4B25HWR7QE", "Bellhaven of Coldwater"),
        ):
            proposal = self.proposals["account:" + account_id]
            self.assertEqual(proposal["classification"], "divested")
            fields = proposal["operations"][0]["fields"]
            self.assertEqual(fields["status"], "Inactive")
            self.assertNotIn("parent_id", fields)
            self.assertIn(name.split()[0], proposal["title"])

    def test_duplicates_and_survivor_choice(self):
        owosso = self.proposals["bellhaven-of-owosso"]
        self.assertEqual(owosso["classification"], "duplicate")
        loser = op_fields(owosso, "001QU150PM4Z15UA71")
        self.assertEqual(loser["status"], "Inactive")
        self.assertEqual(loser["duplicate_of_account"], "001EGU7BMJ942ZTRE6")
        self.assertIsNone(op_fields(owosso, "001EGU7BMJ942ZTRE6"))

        kettering = self.proposals["bellhaven-of-kettering"]
        survivor = op_fields(kettering, "0016KTS1UAWBRXS09J")
        self.assertEqual(survivor["parent_id"], "0015QAPLGS3FVYEEEM")
        self.assertEqual(survivor["name"], "Bellhaven of Kettering")
        for duplicate_id in ("001WR41PYNWXCAE2X4", "001B7XZAA3AFALS9GP"):
            fields = op_fields(kettering, duplicate_id)
            self.assertEqual(fields["duplicate_of_account"], "0016KTS1UAWBRXS09J")
            self.assertEqual(fields["status"], "Inactive")

    def test_address_and_name_fixes_leave_equivalent_streets_alone(self):
        ashtabula = op_fields(self.proposals["bellhaven-of-ashtabula"], "001NXP9X46CWEPSLSV")
        self.assertEqual(ashtabula["billing_street"], "3156 W Prospect Rd")
        self.assertNotIn("phone", ashtabula)
        portsmouth = op_fields(self.proposals["bellhaven-of-portsmouth"], "001CF3LDWVRGL09P4F")
        self.assertEqual(portsmouth, {"billing_zip": "45662"})
        dayton = op_fields(self.proposals["the-arbors-at-bellhaven-dayton"], "0010KJFP601YNTZVDA")
        self.assertEqual(dayton["name"], "The Arbors at Bellhaven - Dayton")
        self.assertNotIn("billing_street", dayton)
        self.assertNotIn("care_type", dayton)

    def test_new_communities_do_not_grab_a_different_address(self):
        for slug in (
            "bellhaven-of-batavia",
            "bellhaven-at-union-square",
            "bellhaven-of-carlisle",
            "amberly-manor",
        ):
            proposal = self.proposals[slug]
            self.assertEqual(proposal["classification"], "create")
            self.assertFalse(any(op["op"] == "patch_account" for op in proposal["operations"]))
        amberly = self.proposals["amberly-manor"]
        collision_ids = {item["account_id"] for item in amberly["evidence"]["name_collisions"]}
        self.assertIn("0015D74ZLRY810RGY5", collision_ids)
        union = self.proposals["bellhaven-at-union-square"]
        same_city_ids = {item["account_id"] for item in union["evidence"]["same_city_accounts"]}
        self.assertIn("001GNU41AVXZRLLJ9P", same_city_ids)

    def test_second_pass_is_empty(self):
        accounts, contacts = simulate(self.accounts, self.contacts, self.plan["proposals"])
        again = build_plan(self.locations, accounts, contacts)
        leftovers = [(item["subject_key"], item["title"]) for item in again["proposals"]]
        self.assertEqual(leftovers, [])

    def _account(self, account_id):
        return next(account for account in self.accounts if account["account_id"] == account_id)


class ReviewGateTests(unittest.TestCase):
    def test_a_person_must_sign_the_decision(self):
        self.assertIsNotNone(review_gate({"action": ["approve"]}))
        self.assertIsNotNone(review_gate({"action": ["approve"], "reviewer": ["Ada"], "reviewed": ["no"]}))
        self.assertIsNone(
            review_gate({"action": ["reject"], "reviewer": ["Ada Lovelace"], "reviewed": ["yes"]})
        )


class StoreTests(unittest.TestCase):
    def test_decided_rows_are_not_reproposed(self):
        locations, accounts, contacts = load()
        plan = build_plan(locations, accounts, contacts)
        sample = plan["proposals"][0]
        with tempfile.TemporaryDirectory() as tmp:
            conn = connect(Path(tmp) / "review.db")
            sync_proposals(conn, plan["proposals"], {"started_at": "t"})
            pending = list_proposals(conn, status="pending")
            self.assertEqual(len(pending), len(plan["proposals"]))
            fp = fingerprint(sample)
            conn.execute("UPDATE proposals SET status = 'rejected' WHERE fingerprint = ?", (fp,))
            conn.commit()
            stats = sync_proposals(conn, plan["proposals"], {"started_at": "t2"})
            self.assertEqual(stats["skipped_decided"], 1)
            self.assertEqual(stats["inserted"], 0)
            self.assertEqual(get_proposal(conn, fp)["status"], "rejected")
            # A pending row whose condition disappeared is superseded, not deleted.
            rest = [item for item in plan["proposals"] if fingerprint(item) != fp]
            stats = sync_proposals(conn, rest, {"started_at": "t3"})
            self.assertEqual(stats["superseded"], len(plan["proposals"]) - 1 - stats["updated"])
            self.assertEqual(get_proposal(conn, fp)["status"], "rejected")

    def test_void_reopens_a_rejected_proposal(self):
        locations, accounts, contacts = load()
        plan = build_plan(locations, accounts, contacts)
        sample = plan["proposals"][0]
        with tempfile.TemporaryDirectory() as tmp:
            conn = connect(Path(tmp) / "review.db")
            sync_proposals(conn, plan["proposals"], {"started_at": "t"})
            fp = fingerprint(sample)
            conn.execute(
                "UPDATE proposals SET status = 'rejected', reviewer_name = 'Ada' WHERE fingerprint = ?",
                (fp,),
            )
            conn.commit()
            self.assertTrue(reopen(conn, fp, "Peaches", "Rejected the wrong community"))
            row = get_proposal(conn, fp)
            self.assertEqual(row["status"], "pending")
            self.assertEqual(row["reviewer_name"], "")
            self.assertEqual(row["apply_log"][-1]["op"], "void")
            self.assertFalse(reopen(conn, fp, "Peaches", "again"))
            stats = sync_proposals(conn, plan["proposals"], {"started_at": "t2"})
            self.assertEqual(stats["skipped_decided"], 0)


if __name__ == "__main__":
    unittest.main()
