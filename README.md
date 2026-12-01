# Bellhaven ownership sync

Reconciles [Bellhaven Senior Living](https://analyst-assessment-production.up.railway.app/communities) with the CRM sandbox. The website is the current operator list. The CRM is what sales actually uses. A daily scrape proposes the difference, and a person approves every write.

## Run it

```bash
cp .env.example .env   # then set CRM_TOKEN
python3 -m unittest discover -s tests
python3 -m bellhaven_sync.pipeline
python3 -m bellhaven_sync.review_app
```

Open http://127.0.0.1:8765. “Scrape the website and refresh the queue” does the same thing as the pipeline. Each row has a human review step: a name and a confirmation that the evidence was read. Approve writes through the API. Reject stores the decision in `data/review.db` and will not ask again. There is no approve-all.

The schedule that should actually run is `deploy/crontab.example` on the same machine as the review database. `.github/workflows/daily-sync.yml` is the same job expressed for GitHub Actions. Neither one writes to the CRM.

## Layout

- `bellhaven_sync/scrape.py` reads the paginated directory plus the homepage, so Bellhaven Meadows of Findlay is included even though it is not in the directory count.
- `bellhaven_sync/match.py` is a pure function from locations, accounts, and contacts to proposals.
- `bellhaven_sync/store.py` remembers approvals and rejections.
- `bellhaven_sync/apply.py` performs the approved writes. A retried create is reused if the same name, parent, and street already exist.
- `bellhaven_sync/review_app.py` is the local review UI, including a live CRM search.
