# Attention Inbox (V1)

Attention Inbox is a single-service FastAPI app that:
- connects multiple Gmail accounts
- polls unread/recent messages on a schedule
- normalizes and stores messages in SQLite
- applies a heuristic pass first, then supports manual OpenAI batch scoring
- ranks a feed of important messages with action controls

## Stack
- Python 3.11+
- FastAPI + Jinja2 + HTMX
- SQLite + SQLAlchemy
- APScheduler (in-process)
- Gmail OAuth + Gmail API (read-only)

## Quick Start
1. Create and activate a virtualenv.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy env:
   ```bash
   cp .env.example .env
   ```
4. Set at least:
   - `APP_SECRET_KEY`
   - `APP_PASSWORD`
   - `TOKEN_ENC_KEY`
   - OAuth credentials (`GOOGLE_*`)
5. Run:
   ```bash
   uvicorn app.main:app --reload
   ```
6. Open `http://localhost:8000/login`.

## OAuth Redirects
Set redirect URIs in provider consoles:
- Gmail: `http://localhost:8000/auth/gmail/callback`

`BASE_URL` must match your deployed host.

## Scoring Behavior
- New emails start in `Unscored`.
- Heuristic scoring runs automatically for candidates and places items into:
  - `Important` (high-confidence top band)
  - `Unimportant` (high-confidence bottom band)
  - `Needs Scoring` (middle-confidence band)
- `Needs Scoring` has a manual button to send the 5 most recent items to OpenAI.
- Caching key: `sha256(sender_email + subject + snippet)`.
- Retry: up to 3 total attempts for JSON schema validation.
- Fallback score: importance `20`, reason `unclassified`.

## Inbox Tabs
- `Important`: scored and high-confidence important emails.
- `Unimportant`: scored and high-confidence low-priority emails.
- `Unscored`: emails with no score yet.
- `Needs Scoring`: heuristic middle-band emails awaiting manual OpenAI scoring.
- `Recent`: recent non-handled mail regardless of score.
- `Snoozed`: currently snoozed mail.

## Manual Actions
- `Sync Now` button to fetch mail immediately without waiting for scheduler interval.
- `Score 5 Most Recent With OpenAI` in the `Needs Scoring` tab.

## Ranking
`final_score = llm_score + unread_boost + pinned_boost + optional_work_boost - age_decay`
- unread boost: +10
- pinned sender: +15
- work relationship during work hours: +5
- age decay: after 24h, -1/hour capped at -30

## Admin + Operations
- `/admin/status` shows sync/account and scored/unscored counts.
- Logs include sync/scoring counts and errors (without body text logging).

## Demo Data
Create fake data:
```bash
python scripts/seed_demo_data.py
```

## Tests
```bash
pytest -q
```

## Security Notes
- `.env` and `*.db` are ignored by git.
- Never commit real API keys or OAuth client secrets.

## V1 Constraints
- Single process scheduler (no horizontal scaling)
- Polling-based sync (no push notifications)
- Limited sync history window
- Link-back URLs are best effort

## Docker
Build and run:
```bash
docker build -t attention-inbox .
docker run --env-file .env -p 8000:8000 -v $(pwd):/app attention-inbox
```

Use a persistent volume for SQLite in real deployment.
