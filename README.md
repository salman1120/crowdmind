# Crowd Mind

Crowd Mind helps founders, students, and product managers in India explore demand before building. A simulated panel grounded in YouTube comments debates an idea and price, then reports estimated purchase intent, top objections, and a better offer.

Iteration I1 runs the FastAPI health endpoint and the Next.js status page without API keys.

## Run locally

Use Python 3.12 and Node.js 24 with npm. Start the API from the repository root.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r src/api/requirements-dev.txt
FRONTEND_ORIGIN=http://localhost:3000 python -m uvicorn src.api.main:app --reload
```

In a second terminal, start the web app from the repository root.

```bash
cd src/web
npm ci
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

Open <http://localhost:3000>. The page displays **API ok** when it receives `{"status":"ok"}` from `/health`, and **API down** after an unsuccessful check. The check runs when the page loads.

`FRONTEND_ORIGIN` must match the browser origin exactly. `NEXT_PUBLIC_API_URL` is the API base URL and must be set before starting dev or building when it differs from the local default.

## Verify I1

From the repository root with the Python environment activated and dependencies installed:

```bash
python -m pytest tests/api/test_health.py
(cd src/web && npm run build)
```

See [AGENTS.md](AGENTS.md) for project conventions and [the SDLC checklist](docs/sdlc.md) for progress.
