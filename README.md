# Scout | Company intelligence for developer onboarding

Scout prioritizes outreach for a hypothetical team that automates developer onboarding. A **Fit** sells software to technical users and has evidence of a developer adoption path, such as SDK setup. **No fit** requires positive contrary evidence. **Review** means a person should investigate. Popularity, spend and purchase intent are different questions. Confidence is a model assessment with evidence caps, not a calibrated probability.

## Try the recorded example

Use Python 3.12 from this directory.

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    python -m unittest -v
    python demo.py

Open http://127.0.0.1:8080, enter **demo**, and click **Run pipeline** twice. The second pass should show zero processed and zero synced. The demo uses a temporary SQLite database, a simulated Sheet and recorded PostHog signals and a Codex-prepared sample verdict from sample.txt. It exercises validation, persistence, synchronization logic, HTTP endpoints and UI. It makes no paid calls. Restart to reset.

## Production setup on free plans

1. Push this directory, including .github, to a GitHub repository. Enable Actions. Use one instance and one Gunicorn worker. A lock serializes runs inside that process.
2. In Google Cloud, enable Google Sheets API, create a service account without project-wide roles and generate a JSON key. Give its client_email Editor access to the target Sheet only. Keep the JSON in the host secret store, outside Git. Use the prepared Sheet or a tab named **Companies**. A1:J1 should be Company, Domain, Status, Fit, Confidence, Reason, Evidence, Follow-up, Checked UTC, Source domain. Add names and bare domains in A:B from row 2. C:J belong to Scout. Share with reviewers as editors. Avoid sorting during writes.
3. Create a free Neon PostgreSQL database. Copy the direct connection URL including sslmode=require. The app creates its results table. Never use local SQLite on an ephemeral host.
4. Create a free-tier Google AI Studio key without billing. Confirm an available JSON-capable model. Default is gemini-2.5-flash-lite. Override MODEL if needed. MODEL_URL accepts an OpenAI-compatible chat completions endpoint. Only public signal excerpts and URLs reach the model. Free providers may retain prompts.
5. In Render choose New → Blueprint, connect the repo and use render.yaml. Set DATABASE_URL, GOOGLE_CREDENTIALS (the entire JSON), SHEET_ID (between /d/ and /edit), MODEL_KEY. Render generates RUN_TOKEN. Keep it private. Do not enable paid upgrades. Check /health and the dashboard at the assigned HTTPS URL.
6. In GitHub → Settings → Secrets and variables → Actions, set variable APP_URL to that URL without trailing slash and secret RUN_TOKEN to the Render value. Check runs lint, tests and Docker smoke checks on every push. Refresh companies runs at minutes 17 and 47 UTC each hour on the default branch, with manual dispatch too. GitHub may delay schedules. A free host may cold start. Use a dedicated demo deployment and share its operator token privately with reviewers, then rotate it.
7. Verify with a new domain. Trigger a run, check C:J, open a citation, then trigger again and verify the unchanged row is skipped. Add another domain and confirm the scheduled workflow picks it up. Do this before submitting links.

## API

    curl -fsS "$APP_URL/health"
    curl -fsS -X POST -H "Authorization: Bearer $RUN_TOKEN" "$APP_URL/api/run"
    curl -fsS -H "Authorization: Bearer $RUN_TOKEN" "$APP_URL/api/status"
    curl -fsS -H "Authorization: Bearer $RUN_TOKEN" "$APP_URL/api/results"

POST returns 202 while work continues or 409 if busy. Status is process-local. Results are durable. For local production testing export the same secrets and run:

    docker build -t scout .
    docker run --rm -p 8000:8000 -e RUN_TOKEN -e GOOGLE_CREDENTIALS -e MODEL_KEY -e DATABASE_URL -e SHEET_ID scout

## Decisions and failure modes

- Each run rereads Sheets, groups normalized domains and prioritizes unseen inputs. Five new or expired domains per run bounds free-tier usage. Cached results live for seven days. Missing sources never imply negative fit.
- Playwright launches Chromium to read visible homepage text. Only HTTPS documents at the submitted apex or www name are allowed. Addresses are pinned to public IPv4. Scripts, third-party resources and service workers are disabled. JS-only pages, cross-domain redirects and challenges may yield no signal. No login or CAPTCHA bypass. Use trusted Sheet editors and isolated hosting with outbound network controls.
- Hacker News Algolia surfaces story titles linking to the domain. npm supplies packages whose homepage matches the domain or its subdomains. Both checks are limited to the first page. Community mentions and publisher-supplied metadata are fallible.
- PostgreSQL stores one JSON payload per domain before inference, then upserts the verdict. A single table keeps this small workload inspectable. SQLite uses the same key locally. A failed model call can reuse evidence for 24 hours. Failed domains become eligible after 15 minutes. A failed Sheet write can be repaired from the DB without another inference. Each write rereads the domain and uses RAW to prevent formula execution. The read and write are separate operations. Column J exposes stale results after edits. Deleted inputs remain in storage.
- Exact quote checks reject invented excerpts. Fewer than two cited channels or no cited homepage forces Review at 45% maximum. Other Review decisions are capped at 60%. Quotes do not prove the inference. Reviewers should open links and verify the interpretation.
- Next steps for higher volume are a durable queue with per-domain leases, quota-aware backoff, append-only history, batched Sheet updates keyed by row metadata, and calibration against labeled examples. Currently a restart can interrupt work, and the next schedule repairs it. A refresh replaces the previous snapshot.
