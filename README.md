# GearGenie

A maintenance assistant for shop-floor technicians. Pick a machine (or photograph its nameplate), describe the
fault, and get step-by-step checks with page citations from the manual, plus fixes your own team has logged.

## Start it

```powershell
.\start.ps1          # http://localhost:8000
.\start.ps1 -Lan     # also reachable from a phone on the same Wi-Fi
```

The first question after a restart takes longer while the search models load.

Demo accounts (development only):

| Username   | Password   | Can do                                              |
|------------|------------|-----------------------------------------------------|
| technician | tech12345  | Ask, scan photos, add fixes                          |
| supervisor | super12345 | The above, approve or reject fixes, see quality      |
| admin      | admin12345 | The above, manage manuals, machines, users, run tests |

Change or replace these before anyone else can reach the app.

## Set up on another computer

Needs Python 3.12 (uv can fetch it), [uv](https://docs.astral.sh/uv/), Node 22+ and pnpm.

1. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY`.
2. Put manuals in `data/manuals/` named `delta_ms300.pdf`, `abb_acs355.pdf`, `siemens_v20.pdf`,
   `kirloskar.pdf` (all optional; you can also upload any PDF in the app).
3. Run `.\setup.ps1`, then `.\start.ps1`.

Manuals belong to their makers. Download them from the vendor and do not commit or redistribute them
(`data/` is ignored by git).

## How it works

```
PDF ── PyMuPDF ──> chunks (one page each; fault-table rows kept whole)
                      │
question ──> machine filter ──> BM25 + vector search (Qdrant) + exact fault-code match
                      │
             cross-encoder re-ranker ──> top 6 passages + similar logged fixes
                      │
             Gemini ──> steps and warnings, each citing a passage; uncited ones are dropped
```

- Embeddings (`bge-small-en`) and re-ranker (`MiniLM`) run locally on the CPU. Gemini is used for writing
  answers, reading photos and judging faithfulness.
- If Gemini is unavailable, the app still shows the matching manual passages.
- Delta prints fault codes as pictures in its error chapter; the codes are recovered from the manual's own
  fault-record list.
- Logged fixes from technicians are marked "not reviewed" until a supervisor approves them. Rejected ones are
  never used. The 200 starter entries are synthetic and labelled "sample data" in the app.

## Quality

The Quality page runs the 100 questions in `eval/questions.json` (88 answerable, 12 that the manuals do not
cover) against the Delta MS300, ABB ACS355 and Siemens V20 manuals.

Retrieval, 88 questions, measured 2026-12-11:

| Method             | Right page in top 5 | Ranked first |
|--------------------|---------------------|--------------|
| Keyword only       | 95.5%               | 70.5%        |
| Vectors only       | 90.9%               | 77.3%        |
| Hybrid             | 97.7%               | 80.7%        |
| Hybrid + re-ranker | 100%                | 92.0%        |

Read these with care: the questions were written by the AI that built the app, after reading the manual pages.
Add questions in your own technicians' words before quoting the numbers.

Answer quality was measured on a 20-question sample only (see the Quality page). The judge is also Gemini, so
treat faithfulness as an estimate. RAGAS is not used; the judge in `backend/app/evaluate.py` measures
faithfulness and hallucination rate directly.

## Tests

```powershell
cd backend; .\.venv\Scripts\python.exe -m pytest      # no network or API key needed
cd frontend; pnpm run build                           # type-checks and builds the web app
```

## Deploy

`docker compose up --build` runs the app with Postgres and Qdrant. Set `GEMINI_API_KEY`, `ADMIN_PASSWORD` and
`POSTGRES_PASSWORD` in `.env` first. Put it behind HTTPS (Render, Railway or a reverse proxy) and set
`FORWARDED_ALLOW_IPS` to the proxy's address so cookies are marked secure. Allow at least 2 GB of memory.

The Docker files have **not** been built or run yet (Docker is not installed on the development laptop).

## Limits

- Scanned PDFs without a text layer are rejected; they need OCR first.
- Wiring diagrams are not read as text. Tap a citation to see the page image.
- Without Docker, the app uses SQLite and an embedded Qdrant, so run only one server process.
- On an 8 GB laptop, close heavy apps while processing large manuals.
- Always follow the manufacturer's manual and your site's lock-out procedure.

## Layout

```
backend/app/   ingest, search, answer, vision, evaluate, auth, API
backend/tests/ automated tests
frontend/      Next.js app (exported as static files, served by the API)
eval/          test questions
docs/          mind map
```
