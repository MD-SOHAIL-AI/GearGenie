# GearGenie

**A troubleshooting assistant for maintenance technicians that answers from your own machine manuals and shows
you the page.**

A drive trips at 2 a.m. The manual is 400 pages long and somewhere in a cupboard. With GearGenie the technician
types the fault code or describes the problem on their phone and gets:

- an answer in plain words, with each step linked to the manual page it came from
- what fixed the same fault before at this site
- an honest label when the manual doesn't cover the question, so they know when to stop trusting it

It is built for one plant's maintenance team. It also keeps a record of every machine and every fault, from the
first report to a verified fix.

![Chat answer with page citations and past fixes](docs/screenshots/chat-answer.png)

## What it does

**Ask about a fault**
- A chat like ChatGPT or Claude, but grounded in the manuals you upload. It remembers the conversation, so
  "what can we do for this?" is understood.
- Every step cites a manual page. Tap the page number to see the page itself. Steps that can't be traced to a
  page are dropped before they reach the screen.
- **Three honest coverage levels:**
  - *From your manual:* the manual covers exactly what was asked.
  - *Related pages, not an exact match:* for example, other encoder faults when your exact code isn't listed.
  - *Not found in your manual:* it says so, then offers general checks clearly labelled as not from the manual.
- **Fix log:** fixes your own technicians have logged appear next to the manual's advice. They are marked as
  unreviewed until a supervisor approves them.
- **Photo of the nameplate or display:** reads the model and fault code from a phone photo.
- **On the phone:** voice typing, read aloud, and a dark mode.

**Machine records and fault cases**
- **Machine records:** one per physical machine, with its model, tag and location. Each shows its state
  (running, fault open or stopped) and has a printable **QR label** that opens its page.
- **Fault cases:**
  - Report a fault in seconds, then log notes and readings (voltage, current, insulation resistance) while
    you work.
  - Cases go Open → In progress → Resolved → Verified. Only a supervisor can verify.
  - Downtime is counted automatically while the machine is stopped.
  - **Repeat-fault warning:** if the same code hit the same machine in the last 30 days, the case shows what
    was tried last time.
  - **Diagnose with GearGenie** opens a chat that already knows the readings and notes on the case.
  - Resolving a case adds its cause and fix to the fix log, so the next answer can suggest it.

**For supervisors and admins**
- A quality page: retrieval benchmarks, answer faithfulness checks, and answers technicians marked as not
  helpful.
- Manual upload and processing, machine models, and user accounts with roles (technician, supervisor, admin).

| | |
|---|---|
| ![Answer when the manual does not cover the question](docs/screenshots/not-in-manual.png) | ![A fault case with readings and notes](docs/screenshots/fault-case.png) |
| The manual doesn't list F0235: GearGenie says so and labels its general advice | A fault case: readings, notes, status and downtime |

![Machines page](docs/screenshots/machines.png)

## Quick start (Windows)

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you), Node 22+ with
[pnpm](https://pnpm.io/), and a free [Gemini API key](https://aistudio.google.com/apikey).

```powershell
git clone https://github.com/MD-SOHAIL-AI/GearGenie.git
cd GearGenie
copy .env.example .env      # then put your GEMINI_API_KEY in .env
.\setup.ps1                 # installs packages, builds the web app, loads manuals and 200 sample fix-log entries
.\start.ps1                 # http://localhost:8000
```

`.\start.ps1 -Lan` makes the app reachable from phones on the same Wi-Fi, and is needed for the QR labels to
work. Change the demo passwords first.

The first question after a start takes longer while the search models load.

### Manuals

Manuals are not included: they belong to their makers. Download them from the vendor and either:

- put them in `data/manuals/` as `delta_ms300.pdf`, `abb_acs355.pdf`, `siemens_v20.pdf` or `kirloskar.pdf`
  before running `setup.ps1`, or
- upload any text-based PDF later from the **Manuals** page (admin).

`data/` is ignored by git, so manuals, the database and the search index never get committed.

### Demo accounts (development only)

| Username   | Password   | Can do |
|------------|------------|--------|
| technician | tech12345  | Chat, report and work on faults, log fixes |
| supervisor | super12345 | The above, plus verify fixes, assign cases, add machines, see quality |
| admin      | admin12345 | The above, plus manage manuals, models and users |

The sign-in page offers them as one-tap buttons. With `APP_ENV=production` there are no demo passwords: an account
is created only for each role whose password you set in `.env` (`ADMIN_PASSWORD` is required).

## How it works

```
PDF ──> PyMuPDF ──> chunks (one per page; fault-table rows kept whole)
                          │
question + recent turns ──> machine filter ──> BM25  +  vector search (Qdrant)  +  exact fault-code match
                          │
                 cross-encoder re-ranker ──> top 6 passages  +  similar logged fixes  +  case notes
                          │
                 Gemini (structured output) ──> reply, cited steps, coverage level, follow-up question
                          │
                 server-side checks: steps without a valid citation are dropped, a claimed match with
                 no traceable step is downgraded, general advice is labelled and only offered when the
                 manual falls short
```

- Embeddings (`bge-small-en`) and the re-ranker (`MiniLM`) run locally on the CPU. Gemini writes the answers,
  reads photos and judges faithfulness. It falls back through several models if one is busy.
- If Gemini is unavailable, the app still shows the matching manual passages.
- Answers stream in stage by stage (searching, passages found, writing) and are saved per user. Chats are
  private: supervisors see ratings and notes, not conversations.

**Stack:** FastAPI · SQLAlchemy (SQLite, or Postgres) · Qdrant (embedded, or server) · fastembed · rank-bm25 ·
Google Gemini · Next.js 16 (static export served by the API) · React 19 · TypeScript

## Quality

The Quality page runs the 100 questions in `eval/questions.json` (88 the manuals answer, 12 they don't) against
the Delta MS300, ABB ACS355 and Siemens V20 manuals.

Retrieval on the 88 answerable questions:

| Method             | Right page in top 5 | Ranked first |
|--------------------|---------------------|--------------|
| Keyword only       | 95.5%               | 70.5%        |
| Vectors only       | 90.9%               | 77.3%        |
| Hybrid             | 97.7%               | 80.7%        |
| Hybrid + re-ranker | **100%**            | **92.0%**    |

Read these with care: the questions were written by an AI after reading the manual pages, so they are easier
than real ones. Add questions in your own technicians' words before quoting the numbers. Answer faithfulness is
judged by Gemini on a sample, so treat it as an estimate.

## Tests

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest   # 28 tests, no network or API key needed
cd frontend; pnpm run build                          # type-checks and builds the web app
```

Browser tests run the whole app in headless Microsoft Edge with Playwright. The server must be running on
:8000, and each test run makes a few Gemini calls:

```powershell
cd e2e
uv venv; uv pip install playwright
.\.venv\Scripts\python.exe chat_test.py  ..\data\e2e-shots   # chat, citations, follow-ups, feedback, mobile
.\.venv\Scripts\python.exe cases_test.py ..\data\e2e-shots   # machines, QR label, a fault case end to end
```

They sign in as a throwaway account and delete it afterwards, so the demo accounts are never touched.

## Configuration

All settings live in `.env` (see `.env.example`):

| Setting | What it does |
|---|---|
| `GEMINI_API_KEY` | Required for written answers and photo reading |
| `GEMINI_MODELS` | Models to try, in order |
| `GENERAL_ADVICE=false` | Answer only from manuals; never offer general guidance |
| `DATABASE_URL`, `QDRANT_URL` | Use Postgres and a Qdrant server instead of the embedded ones |
| `MAX_UPLOAD_MB` | Largest manual you can upload |
| `APP_ENV=production` + `ADMIN_PASSWORD`, `JWT_SECRET`, … | Production mode: no demo passwords or sample machines |

## Deploy

`docker compose up --build` runs the app with Postgres and Qdrant. First set `GEMINI_API_KEY`,
`ADMIN_PASSWORD` and `POSTGRES_PASSWORD` in `.env`. Put it behind HTTPS and set `FORWARDED_ALLOW_IPS` to the
proxy's address so cookies are marked secure. Allow at least 2 GB of memory.

> The Docker setup has not been built or run yet: the development laptop has no Docker. Expect to fix small
> issues the first time.

## Limits

- Scanned PDFs without a text layer are rejected; run OCR on them first.
- Wiring diagrams aren't read as text. Open the cited page to see them.
- Without Docker the app uses SQLite and embedded Qdrant, so run only one server process at a time.
- On a laptop with 8 GB of RAM or less, close heavy apps while processing large manuals.
- GearGenie can be wrong. Always check the cited page, follow the manufacturer's manual and your site's
  lock-out procedure.

## Project layout

```
backend/app/     API, ingest, search, answer, chats, cases (machines and fault cases), vision, evaluate, auth
backend/tests/   automated tests (fake models, no network)
frontend/        Next.js app: chat, cases, machines, fix log, quality, manuals, users
e2e/             headless-browser tests
eval/            benchmark questions
docs/            screenshots and a mind map
```
