# How the CRM was corrected

Bellhaven’s site currently publishes 35 communities. Thirty-four are in the paginated directory. Bellhaven Meadows of Findlay is only linked from the homepage (“new this year”), and the homepage copy says 35 communities, so the scraper follows that link too. Each detail page supplies the name, street, city, state, ZIP, care offerings, phone, and administrator.

The CRM parent for this operator is the account named Bellhaven Senior Living (Parent Account). About 60 percent of the facilities we care about are supposed to hang off that record via `parent_id`. The sandbox had drifted: some communities had been acquired and were still filed under Harborview or Cedar Trail, some had been renamed in place, some addresses were PO boxes or a wrong ZIP, a few buildings had two or three accounts, four communities were missing, and three Bellhaven children are no longer on the site. The About page is consistent with that story. It says the Harborview family joined in 2025 and selected Cedar Trail communities joined in 2026.

## Matching

A community matches an account when the normalized street, city, and state agree. Street normalization folds avenue/ave, road/rd, northwest/nw, pike/pk, and the rest of the usual suffixes, so “980 West Michigan Avenue” and “980 W Michigan Ave” are the same building and do not generate an address edit.

Name-only matches are rejected. Amberly Manor in Hudson, Ohio is not the Amberly Manor in Colorado Springs. Bellhaven at Union Square in New Albany is not Union Square Senior Living at 240 Market St, even though they share a city. Those near misses are shown on the proposal as evidence, and the Hudson and New Albany communities are created rather than merged into the wrong building.

The one loose match is Bellhaven of Ashtabula. The CRM record has the right name, city, ZIP, and phone, but the street is “PO Box 517”. That is the same facility with a mailing address. The proposal replaces the street with 3156 W Prospect Rd. Portsmouth is the other address fix: the street matches and the ZIP is 45626 instead of 45662.

When several accounts share a street, one survives:

- Prefer the account already under Bellhaven.
- Then an account with no parent, ahead of one filed under a rival operator.
- Then name similarity, a phone that matches the website, and a contact whose name is the website administrator.
- Ties break on account id so the choice is stable.

That is why the Owosso survivor is the record whose phone is (734) 503-1363 and whose contact is Gloria Lambert, the website administrator. The second Owosso account is marked Inactive and `duplicate_of_account` points at the survivor. Kettering had three zero-balance accounts at 3313 Wilmington Pike (an independent “Kettering Nursing & Rehabilitation”, a Harborview “Kettering Care Centre”, and a Cedar Trail “Kettering Senior Campus”). None of the phones match the site. The independent record survives, is renamed Bellhaven of Kettering, and is parented to Bellhaven. The other two become inactive duplicates. Monroe, Port Clinton, and Erie are the same pattern: the Bellhaven-named account survives, and the Harborview or Cedar Trail shell at the same door is the duplicate.

Care labels are translated, not copied. “Memory Support” is Memory Care. “Short-Term Rehabilitation & Nursing” is Skilled Nursing. Those pairs already agreed on the matched accounts, so the care field is left alone. Where the site lists a second offering (Erie and Findlay both add memory care on top of assisted living), the primary care type stays and the note records the extra offering. The API stores one care type.

Phones are updated when the digits differ. The page labels that number as the community phone, separate from the administrator’s name, so it belongs on the account. Abbreviation-only street differences are not written back.

## Change of ownership

An account is re-parented directly when it does **not** have both lifetime revenue and outstanding AR above zero. Findlay (revenue, no AR, previously independent), Lima (revenue, no AR, still under Harborview), and Zanesville (no revenue, still under Cedar Trail, and the administrator Dale Amato is already the contact) all move onto the existing account. Kettering’s survivor has neither revenue nor AR, so it is re-parented too.

Tiffin and Marietta are the billing-lock cases. Both are already named Bellhaven, both sit under Cedar Trail, and both have revenue and open AR. Their parent, name, status, and address are not touched. A new Bellhaven account is created from the website, the administrator is added as a contact on that new account, and `chow_current_account` on the old account is set to the new id.

Sandusky is the same rule in the other direction. Bellhaven of Sandusky has $130,000 of lifetime revenue and $5,200 of AR, and it is no longer on the website. Millstone Care of Sandusky already exists at 2715 Columbus Ave under Millstone Health Partners. Creating a third account would duplicate a building that the CRM already represents, so the old Bellhaven account is left exactly as it is except `chow_current_account`, which points at the Millstone account. That is the one place the implementation does not literally create a new account: the successor was already there.

Alliance and Coldwater are under Bellhaven, are not on the website, and share their street with nobody else. There is no merge or delete. They are set to Inactive, the parent is left in place so the historical owner is still visible, and the note says why.

## Human review

The scraper never writes. Each proposal opens on its own page with the website listing, the CRM record, revenue, and outstanding AR. At the bottom, a person enters their name and checks that they reviewed that evidence. Approve sends the writes. Reject stores the decision and does not call the API. There is no approve-all. A post that skips the name or the confirmation is refused. The name is kept with the decision, and a later scrape will not ask about that fingerprint again.

## What a second run does

Proposals are fingerprinted from the classification, the subject, and the operations, not from prose. Approving or rejecting a fingerprint sticks. The pipeline will refresh the evidence on a still-pending row, and it will not reopen a decision. A pending row whose condition has gone away is marked superseded rather than deleted.

Before anything is queued, the pipeline applies the proposals to an in-memory copy of the CRM and builds the plan again. If that second plan is not empty, the run aborts instead of saving a queue that would nag forever. The unit tests lock the same property, plus the CHOW, duplicate, re-parent, and “don’t match Colorado” cases.

Creates are also safe to retry. If approval dies after the account exists and before the CHOW pointer is set, the next approval reuses the account with the same name, parent, and street instead of inserting another one.

## Contacts

New accounts (the four missing communities, plus the Tiffin and Marietta CHOW accounts) get the website administrator as a contact. An existing account that we are already patching gets that contact only when nobody of the same name is already on it. Accounts that already match are not reopened just to add a person. Contacts on an inactivated duplicate stay on that account. The API has no merge, and the survivor already has the website administrator where it mattered (Owosso, Port Clinton, Erie, Findlay, Zanesville).

## Schedule

`deploy/crontab.example` runs the pipeline at 7:15am Eastern on the review host. That is the schedule to use, because `data/review.db` has to live next to the app or the “don’t ask again” memory is lost. The GitHub Actions workflow is the same command on a daily cron, for the exercise, and it only proposes.
