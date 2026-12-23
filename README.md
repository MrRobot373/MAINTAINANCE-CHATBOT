# GMS Maintenance

An assistant for people who repair and operate heavy vehicles. Pick a machine, describe the problem, and
get an answer drawn from that machine's own manuals and fault records, with the page it came from.

- **A manual for every vehicle.** Upload PDF, Markdown or text manuals. Each vehicle is searched on its own,
  so answers never mix machines.
- **Shows the page.** Every `[1]` in an answer opens its source, with a picture of the manual page.
- **Answers fit the person.** Workers get safe checks and what to report. Technicians get repair steps.
- **Works without a model.** With no API key, or if the model fails, it shows the matching extracts.
- **Small.** One Python process, SQLite, no GPU and no PyTorch.

## Roles

Each role can do everything the one above it can. Only admins create accounts; there is no public sign-up.

| Role | Can do |
| --- | --- |
| Worker | Ask questions and get operator-level checks |
| Technician | Get full repair steps |
| Engineer | Add and edit vehicles, pictures, manuals and fault records |
| Admin | Create accounts, change roles, reset passwords, deactivate people |

## Run it

Needs Python 3.12 or later.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ADMIN_USERNAME=admin ADMIN_PASSWORD='choose-a-long-one'
export GEMINI_API_KEY=...   # optional, from https://aistudio.google.com/apikey
python main.py              # http://localhost:10000
```

The admin account is created on the first start only. After that, change the password on the profile page.
The app starts with one vehicle, the SANY SY35U, and its 21 fault records.

With Docker:

```bash
docker build -t gms-maintenance .
docker run -p 10000:10000 -v gms-data:/data -e ADMIN_USERNAME=admin -e ADMIN_PASSWORD -e GEMINI_API_KEY gms-maintenance
```

## Settings

All settings are environment variables. The app does not read `.env` files itself.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | none | The first admin account |
| `DATA_DIR` | `data` | Database, manuals and pictures. **Back this folder up** |
| `SECRET_KEY` | generated | Signs login cookies |
| `COOKIE_SECURE` | `false` | Set to `true` behind HTTPS |
| `MAX_UPLOAD_MB` | `100` | Largest manual |
| `GEMINI_API_KEY` | none | Turns on Gemini answers |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Which Gemini model to use |
| `WEB_SEARCH` | `true` | Offers Google Search grounding (Gemini only) |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | none | Any OpenAI-compatible endpoint, used when there is no Gemini key |
| `RATE_LIMIT_PER_MINUTE` | `12` | Questions per person |
| `RATE_LIMIT_PER_DAY` | `1000` | Questions from everyone together, to cap spend |
| `TRUSTED_PROXY_HOPS` | `0` | Reverse proxies in front of the app |

## Deploy on Render

1. Create the service from `render.yaml` and enter `ADMIN_PASSWORD` and `GEMINI_API_KEY` when asked.
   For an existing service, copy the commands and variables from that file into its settings.
2. **Add a disk.** Without one, Render erases accounts, vehicles and manuals on every deploy and restart.
   Disks need a paid plan. The lines to uncomment are in `render.yaml`.

Run a single worker: rate limits, indexing and the search index live in that process.

## How it works

```
manual ─► pages ─► short extracts ─► embeddings ─► SQLite
                                                     │
question ─► embedding + keywords ─► best extracts for this vehicle ─► prompt ─► model ─► cited answer
```

| Path | What it does |
| --- | --- |
| `maintbot/web.py` | Starts the app and guards every request |
| `maintbot/auth.py`, `views/accounts.py` | Accounts, roles, sign-in |
| `maintbot/library.py`, `views/vehicles.py` | Vehicles, pictures, manuals, indexing |
| `maintbot/knowledge.py` | Reads manuals and splits them into extracts |
| `maintbot/embedder.py`, `retrieval.py` | Embeddings (MiniLM on ONNX) and hybrid search |
| `maintbot/chat.py`, `llm.py`, `views/assistant.py` | Prompt, model clients, chat page |
| `knowledge/` | The bundled SY35U data, loaded into a new database |

Good to know:

- Scanned manuals need text recognition (OCR) before uploading. The manual list says how many pages could not be read.
- Diagrams are not searched, only the text around them. The page picture under each answer shows them.
- Search works on English text. Questions in other scripts are translated by the model first.
- Chats are kept in the browser tab and cleared at sign-out. They are not stored on the server.

## Develop

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check . && pytest
python -m evals.run   # search quality on the bundled records
```

`scripts/export_embedder.py` rebuilds the ONNX model from the original weights.

## Limits

Answers are guidance, not a replacement for the manual or a qualified technician.
