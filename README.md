# Scout | Company intelligence for developer onboarding

Scout prioritizes outreach for a hypothetical team that automates developer onboarding. A **Fit** sells software to technical users and has evidence of a developer adoption path, such as SDK setup. **No fit** requires positive contrary evidence. **Review** means a person should investigate. Popularity, spend and purchase intent are different questions. Confidence is a model assessment with evidence caps. Even a score of 100% cannot establish buying intent.

[Open Scout](https://scout-lh2.onrender.com) · [Automated refreshes](https://github.com/Muheet-Mehraj/scout-company-intelligence/actions/workflows/run.yml) · [Build checks](https://github.com/Muheet-Mehraj/scout-company-intelligence/actions/workflows/check.yml)

## Review a company

[Successful unattended run](https://github.com/Muheet-Mehraj/scout-company-intelligence/actions/runs/52559921925) · Five new rows processed and synced on a workflow change.

The public page starts with a labeled PostHog example. Enter the private reviewer token and select **Load results**. Add a company name and domain to the shared Companies tab. Choose **Run pipeline** or wait for the next scheduled refresh. Search for the domain, open the citations and compare them with the rationale. The confidence percentage is a judgment about the available evidence. A pending record appears in the company total but has no verdict yet.

![Scout dashboard showing the company list, citations and follow-up question](docs/dashboard.png)

[Mobile view](docs/mobile.png)

The December 29 acceptance test produced five Fit, two Review and one No fit across eight domains. Seven homepages were captured in Chromium. PostHog used HTML metadata. A repeated run processed and wrote zero rows. The provider returned 100% for several records. This is uncalibrated and should never be used as proof of intent. The npm results may include third-party packages, especially on code hosting platforms.

## Architecture

```mermaid
flowchart LR
    GH[GitHub Actions] -->|Short-lived OIDC token| API[Flask on Render]
    User[Reviewer] -->|Bearer token| API
    API --> Worker[Single worker]
    Sheet[Google Sheets] -->|Read A and B| Worker
    Worker --> Sources[Chromium + Hacker News + npm + GitHub]
    Sources -->|Signals| DB[(PostgreSQL)]
    DB -->|Evidence| Model[Gemini Flash Lite]
    Model --> Check[Validate quotes and confidence]
    Check -->|Verdict| DB
    DB -->|Write C through J| Sheet
    DB -->|Results| API
```

Flask keeps the HTTP surface small. A background thread lets the UI poll while Chromium runs. PostgreSQL keeps the latest result across Render restarts. Gemini supplies structured reasoning, while Python enforces exact citations. GitHub Actions provides scheduling without a separate paid worker.

## Try the recorded example

Use Python 3.12 from this directory.

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    python -m unittest -v
    python demo.py

Open http://127.0.0.1:8080, enter **demo**, and click **Run pipeline** twice. The second pass should show zero processed and zero synced. The demo uses a temporary SQLite database, a simulated Sheet and recorded PostHog signals and a Codex-prepared sample verdict from examples/sample.txt. It exercises validation, persistence, synchronization logic, HTTP endpoints and UI. It makes no paid calls. Restart to reset.

## Production setup on free plans

1. Push this directory, including .github, to a GitHub repository. Enable Actions. Use one instance and one Gunicorn worker. A lock serializes runs inside that process.
2. In Google Cloud, enable Google Sheets API, create a service account without project-wide roles and generate a JSON key. Give its client_email Editor access to the target Sheet only. Keep the JSON in the host secret store, outside Git. Use the prepared Sheet or a tab named **Companies**. A1:J1 should be Company, Domain, Status, Fit, Confidence, Reason, Evidence, Follow-up, Checked UTC, Source domain. Add names and bare domains in A:B from row 2. C:J belong to Scout. Share with reviewers as editors. Avoid sorting during writes.
3. Create a free Neon or Render PostgreSQL database. This deployment uses Render in Singapore. Its free instance expires January 28, 2027. Migrate before expiration. Copy the direct connection URL including sslmode=require. The app creates its results table. Never use local SQLite on an ephemeral host.
4. Create a free-tier Google AI Studio key without billing. Confirm an available JSON-capable model. Default is gemini-3.1-flash-lite. Override MODEL if needed. MODEL_URL accepts an OpenAI-compatible chat completions endpoint. Only public signal excerpts and URLs reach the model. Free providers may retain prompts.
5. In Render choose New → Blueprint, connect the repo and use render.yaml. Set DATABASE_URL, GOOGLE_CREDENTIALS (the entire JSON), SHEET_ID (between /d/ and /edit), MODEL_KEY. Render generates RUN_TOKEN. Keep it private. Do not enable paid upgrades. Check /health and the dashboard at the assigned HTTPS URL.
6. The Check workflow runs lint, tests and a Docker smoke check on push. Refresh companies requests a short-lived GitHub OIDC token and runs every ten minutes, on manual dispatch or on changes to that workflow on main. GitHub can delay or skip cron events. No operator secret is stored in GitHub. Forks must update the URL and audience in .github/workflows/run.yml and the audience, repository name, repository ID and owner ID in scout/scheduler.py and tests. Only the pinned main-branch workflow may trigger and monitor runs via OIDC. It cannot read results. Configure a separate random REVIEW_TOKEN on Render for reviewers. It can view all stored results and trigger runs. Remove it after review. Keep RUN_TOKEN private.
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

- Each run rereads Sheets, groups normalized domains and prioritizes unseen inputs. Five new or expired domains per run bounds free-tier usage. Cached results live for seven days or until the evidence schema changes. Missing sources never imply negative fit.
- Playwright launches Chromium to read visible homepage text. Only HTTPS documents at the submitted apex or www name are allowed, plus the explicit about.gitlab.com redirect for GitLab. Addresses are pinned to public IPv4. Scripts, third-party resources and service workers are disabled. JS-only pages, cross-domain redirects and challenges may yield no signal. A browser timeout can fall back to the public homepage title and description over pinned HTTPS, labeled HTML metadata. Explicit blocks and challenges do not trigger this fallback. No login or CAPTCHA bypass. Use trusted Sheet editors and isolated hosting with outbound network controls.
- Hacker News Algolia surfaces story titles linking to the domain. npm supplies packages whose homepage matches the domain or its subdomains. GitHub profiles must be verified organizations with matching website domains. Search queries are limited to the first page. Community mentions and publisher-supplied metadata are fallible.
- PostgreSQL stores one JSON payload per domain before inference, then upserts the verdict. A single table keeps this small workload inspectable. SQLite uses the same key locally. A failed model call can reuse evidence for 24 hours. Model read timeouts become eligible after two minutes. Other failures wait 15 minutes. A failed Sheet write can be repaired from the DB without another inference. Each write rereads the domain and uses RAW to prevent formula execution. The read and write are separate operations. Column J exposes stale results after edits. Deleted inputs remain in storage.
- The model selects numbered source excerpts. The server resolves those IDs, rejects unknown IDs and verifies every excerpt against its captured source. A definitive call requires two cited channels including the homepage or a verified GitHub organization. Otherwise Scout returns Review at 45% maximum. Other Review decisions are capped at 60%. Quotes do not prove the inference. Reviewers should open links and verify the interpretation.
- Next steps for higher volume are a durable queue with per-domain leases, quota-aware backoff, append-only history, batched Sheet updates keyed by row metadata, and calibration against labeled examples. Currently a restart can interrupt work, and the next schedule repairs it. A refresh replaces the previous snapshot.

## Timer fallback

GitHub's cron is best effort. On Render with PostgreSQL, a worker checks for due work 20 seconds after boot and every 30 seconds afterwards. It starts a refresh if the last start was at least ten minutes ago. Manual and GitHub triggers remain available. A PostgreSQL session advisory lock prevents overlapping runs during a rollout. Use a direct connection, not transaction pooling. The authenticated status endpoint reports the trigger source, UTC timestamps and counters. The scout_runs table retains 30 days of run metadata. Set SCOUT_TIMER=off to disable the local timer.

The free host can sleep. A separate ChatGPT availability check requests the public health endpoint to wake the server. This check is account-specific and is not deployed by cloning the repo. It needs no Scout credentials. A sleeping instance cannot run its own timer until external traffic wakes it. A timer run on Render is distinct from a GitHub schedule event.
