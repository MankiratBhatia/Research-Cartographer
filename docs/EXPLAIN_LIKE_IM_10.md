# Research Cartographer, Explained Like You're 10

> **Just for understanding.** This file is a friendly story about the project. It is *not* a spec.
> When you write real code, trust `docs/IMPLEMENTATION_PLAN.md`, `CLAUDE.md`, and the code itself.

---

## 1. What is this project, in one sentence?

Imagine you want to learn about a huge, confusing topic like "how do robots learn language?"
Thousands of scientists have written thousands of papers about it. Reading them all would take years.

**Research Cartographer is a map-maker.** You type a topic, and it draws you a *map of the field*:
which big groups of ideas exist, which papers matter most, and how the ideas connect to each other.

("Cartographer" is just a fancy word for someone who makes maps.)

And it has one golden rule: **no making stuff up.** Every claim must point to real words in a real paper.
If it can't prove something, it throws it away instead of guessing.

---

## 2. The big picture: a factory with four stations

Think of a cookie factory with four stations in a row. Cookie dough goes in one end, and finished cookies come out the other.

```
  Your topic
      │
      ▼
 ┌──────────┐   ┌──────────┐   ┌───────────┐   ┌──────────┐
 │ 1.SEARCH │ → │ 2. RANK  │ → │3. EXTRACT │ → │  4. MAP  │ → The map!
 └──────────┘   └──────────┘   └───────────┘   └──────────┘
 "Find lots of   "Pick the best  "Read them and  "Group ideas and
  papers"         ones"          note key ideas"  draw connections"
```

1. **Search:** Go to arXiv (a giant free library of science papers) and grab lots of papers about your topic.
2. **Rank:** Too many! Score them and keep the best ~40: relevant, important, and not all saying the same thing.
3. **Extract:** Read each chosen paper and write down its key ideas, *with proof* (the exact words from the paper).
4. **Map:** Group the ideas into themes and draw lines between related ones.

Only two jobs need an AI language model (the "smart reader"): **reading papers to pull out ideas**, and **writing short summaries of each group**. Everything else is regular, predictable code. That makes the project cheaper, faster, and easier to test, because a plain calculator never has a bad day, but a smart reader sometimes does.

---

## 3. Where are we right now?

The project is built in **phases**, like building a house: foundation first, then walls, then roof.

| Phase | What it is | Status |
|-------|-----------|--------|
| **0** | Foundations: the empty building with lights, plumbing, and a doorbell | ✅ Done |
| 1 | Search arXiv | Planned |
| 2 | Database (memory) | Planned |
| 3 | Ranking | Planned |
| 4+ | Reading with AI, graph, website, evaluation, deployment | Planned |

So today the app does exactly one thing: when you knock on `/api/health`, it says "I'm alive!"
That sounds tiny, but it proves the whole building (settings, logging, web server, tests, Docker) works.

---

## 4. The files, and who talks to whom

Here are the important files, as characters in a story.

```
research-cartographer/
├── backend/
│   ├── app/
│   │   ├── __init__.py        → the name tag (holds the version number)
│   │   ├── config.py          → the Rulebook (all settings)
│   │   ├── logging_conf.py    → the Diary (how we write down what happens)
│   │   ├── main.py            → the Boss (builds the whole app)
│   │   └── api/routers/
│   │       └── health.py      → the Doorbell (/api/health)
│   ├── tests/                 → the Inspectors (check everything works)
│   ├── pyproject.toml         → the Shopping List + house rules
│   └── Dockerfile             → the Moving Box recipe
├── config/ranking.yaml        → a notepad for scoring weights (empty for now)
├── .env.example               → a template for secret/personal settings
├── docker-compose.yml         → the "start everything" button
├── Makefile                   → shortcut buttons (make run, make test…)
└── .github/workflows/ci.yml   → the Robot Teacher who grades every change
```

### The characters

- **`config.py`, the Rulebook.** Everything adjustable (log level, which AI model, how many papers to keep) lives here in one tidy place called `Settings`. It reads values from the environment or a `.env` file. Nobody else is allowed to peek at the environment directly; they must ask the Rulebook. That way, there's one source of truth.

- **`logging_conf.py`, the Diary.** Instead of scribbling messy `print` notes, the app writes neat one-line JSON entries like `{"event": "application_startup", "level": "info", ...}`. Computers can search and filter that easily. It can also stick a `job_id` label on every line, so when a long job runs for minutes you can follow just *its* story.

- **`main.py`, the Boss.** It reads the Rulebook, opens the Diary, builds the web app, adds safety rules (CORS), and plugs in the Doorbell. It's the *only* file allowed to connect the big pieces together.

- **`health.py`, the Doorbell.** Ring it (`GET /api/health`) and it answers: "status ok, version 0.1.0, environment local, database: unchecked…" The database and search index don't exist yet, so it honestly says "unchecked" instead of lying with "ok".

- **`tests/`, the Inspectors.** Small programs that poke the app and check the answers are right. `conftest.py` is their toolbox (for example, a fake browser that talks to the app without needing a real server).

### The connection map (who imports whom)

```
        main.py  (the Boss)
       /   |    \
      ▼    ▼     ▼
 health.py  config.py  logging_conf.py
      │
      └──→ config.py
```

The golden rule of the building is **"arrows only point down."** Later, when more floors exist, it will look like this:

```
   api  (the front desk)
    ↓
   pipeline  (the factory manager)
    ↓
   ingestion · ranking · extraction · graph · landscape  (the workers)
    ↓
   storage  (the warehouse)
```

- The front desk can call the manager. The manager can call workers. Workers can use the warehouse.
- **Never the other way around.** A warehouse shouldn't know the front desk exists.
- `config.py` and `logging_conf.py` sit under *everything* and import nothing from the app, so anyone can use them with no tangled loops.

Why bother? If every file could call every other file, changing one thing would break ten others, like a plate of spaghetti. Straight, one-way lines keep it clean.

---

## 5. What happens when you press "run"?

1. You type `make run`. The Makefile secretly runs `uvicorn app.main:app`.
2. **uvicorn** (the web server) opens the door and says: "Anyone who knocks on port 8000, I'll pass to the app."
3. It imports `main.py`, which calls `create_app()`:
   - loads settings from the Rulebook
   - sets up the Diary
   - builds the FastAPI app
   - adds the CORS rule
   - plugs in the Doorbell
4. The Diary writes "application_startup".
5. You visit `http://localhost:8000/api/health`. uvicorn hands the request to FastAPI, FastAPI finds the Doorbell route, and `health()` runs and builds a `HealthResponse`. FastAPI turns it into JSON and sends it back.
6. You see `{"status":"ok", ...}`. 🎉

Bonus: `http://localhost:8000/docs` shows an automatic, clickable instruction manual for the API. FastAPI makes that for free from the code.

---

## 6. The backend concepts, in kid language

| Concept | Kid explanation |
|--------|----------------|
| **Backend** | The kitchen of a restaurant. You never see it, but it makes the food. The website (frontend) is the dining room. |
| **API** | The waiter. You ask for something by following the menu rules; it brings back an answer. |
| **Endpoint / route** | One item on the menu, like `/api/health`. |
| **HTTP GET / POST** | "GET" means "show me something." "POST" means "here's something, please do work with it." |
| **JSON** | A way to write information that both humans and computers can read: `{"name": "Sam"}`. |
| **FastAPI** | A toolkit that makes building the waiter and menu fast and easy. |
| **uvicorn** | The doorman who stands at the door and passes visitors to FastAPI. |
| **Pydantic** | A strict teacher: "Your age must be a number, not `banana`." It checks data shapes and rejects bad data early. Settings and responses use it. |
| **Environment variables / `.env`** | Sticky notes you hand the app when it starts ("use this AI model", "log at INFO"). Different places (laptop, server) can give different notes without changing code. |
| **Secrets** | Passwords and API keys. They go in `.env`, which is git-ignored, never in the code. |
| **Logging (structlog)** | The app's diary. JSON lines make it searchable. |
| **CORS** | A bouncer rule. Browsers block a website from calling a different website's API unless the API says "that one is allowed." The list of allowed sites is in `ALLOWED_ORIGINS`. |
| **Dependency injection / caching (`lru_cache`)** | `get_settings()` reads the Rulebook once, then hands out the same copy every time. No need to re-read it over and over. |
| **Lifespan** | Code that runs once when the app wakes up and once when it goes to sleep (later: load the embedding model, open the database). |
| **Router** | A small chapter of the menu, such as "health stuff". Many chapters get stapled together in `main.py`. |
| **Testing (pytest)** | Writing little programs that check your program. If someone breaks something, a test turns red. |
| **Linting (ruff)** | A spell-checker and style-checker for code. |
| **Type checking (mypy)** | Checks you don't put a banana where a number belongs, before running anything. |
| **Docker** | A shipping container for your app: the app plus everything it needs, so it runs the same on any computer. |
| **docker-compose** | A button that starts the container with the right settings and folders attached. |
| **CI (GitHub Actions)** | A robot teacher. Every time you push code, it re-runs lint, type check, and tests on a clean computer. |
| **Makefile** | A page of shortcuts so you type `make test` instead of a long command. |
| **Virtual environment (`.venv`)** | A private toolbox for this project's Python libraries so they don't mix with other projects. |

---

## 7. The ideas behind the future pipeline

These parts aren't built yet, but they're the heart of the project. Here's the plan in simple terms.

### Search (Phase 1)
Politely ask arXiv for papers (waiting a few seconds between requests, since it's a free service), clean up the messy text, and remove duplicates (the same paper can show up twice).

### Database (Phase 2)
Memory. Papers, topics, and jobs get saved so we don't redo work. Starts with SQLite, which is just a single file.

### Ranking (Phase 3), the "who is most useful?" contest
Each paper gets points from several judges:
- **Meaning match (embeddings):** turn text into a list of numbers that capture its *meaning*, so "car" and "automobile" land near each other. Then see which papers are closest to your topic.
- **Word match:** do the actual words overlap?
- **Recency:** is it new?
- **Influence:** do lots of other papers cite it?

Then **MMR** picks papers that are good *and different from each other*, so you don't get 40 copies of the same idea. The weights live in `config/ranking.yaml` so you can tweak them without touching code.

### Extraction (Phase 4), the careful reader
The AI reads each paper and fills in a form: "key idea, method, claim…". Then plain code **checks that every quote actually appears in the paper**. No match means the claim is thrown out. This is the "no making stuff up" rule in action.

### Graph and landscape (later)
Papers and ideas become dots; relationships become lines. Similar dots get grouped into **themes** (clustering). The AI writes a short summary per theme, with citations.

### Jobs (later)
Building a map takes minutes, so it runs as a **background job**. You start it, get a ticket (job id), and the website checks back on progress. The Diary's `job_id` label exists for exactly this.

### Cost guard
`MAX_COST_INR_PER_JOB` is a spending limit, because AI calls cost money. It's why most of the work is regular code.

---

## 8. The whole story in one paragraph

You type a topic into a website. The website knocks on the backend's API door. The backend (built with FastAPI, run by uvicorn, configured by the Rulebook, and keeping a Diary) starts a background job. That job runs the four-station factory: it *searches* arXiv, *ranks* the best papers, has an AI *extract* key ideas that are each checked against the real text, and *maps* them into themes and connections. The results are stored in a database and shown to you as an interactive map, where every claim links back to real words in a real paper. Tests, a linter, a type checker, Docker, and a robot teacher (CI) make sure the whole machine stays healthy as it grows.

Right now, only the front door and the foundation exist, and they work. 🏗️
