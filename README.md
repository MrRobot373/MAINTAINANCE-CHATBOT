# GMS Maintenance

An assistant for people who repair and drive vehicles: cars, motorcycles, trucks, excavators, cranes and more.
Pick a vehicle, describe the problem, and get an answer drawn from its own manuals and fault records, with the
page it came from.

- **Many manuals per vehicle.** Upload several PDF, Markdown or text files at once. Each vehicle is searched on
  its own, so answers never mix vehicles.
- **Check along.** Every `[1]` in an answer opens its source, and the manual opens at that page beside the chat.
- **Answers fit the person.** Workers get safe checks and what to report. Technicians get repair steps.
- **Admins stay in control.** API keys, the model and the context sent to it are managed on the site.
- **Works without a model.** With no API key, or if the model fails, it shows the matching extracts.
- **Small.** One Python process, SQLite, no GPU and no PyTorch.

![The manual open next to an answer](docs/images/manual-viewer.webp)

**Guides:** [users](docs/user-guide.md), [engineers](docs/engineer-guide.md), [admins](docs/admin-guide.md),
[operations](docs/operations.md) and the [test report](docs/test-report.md).

## Roles

Each role can do everything the one above it can. Only admins create accounts; there is no public sign-up.

| Role | Can do |
| --- | --- |
| Worker | Ask questions and get operator-level checks |
| Technician | Get full repair steps |
| Engineer | Add and edit vehicles, pictures, manuals and fault records |
| Admin | Manage accounts, API keys, the model and the context |

## Run it

Needs Python 3.12 or later.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ADMIN_USERNAME=admin ADMIN_PASSWORD='choose-a-long-one'
python main.py              # http://localhost:10000
```

The admin account is created on the first start only. After that, change the password on the profile page.
Then sign in and, under **API keys**, add a key from [build.nvidia.com](https://build.nvidia.com).

The app starts with one vehicle, the SANY SY35U, and its 21 fault records. **Add vehicle > Add sample vehicles** adds a
motorcycle, a car, a truck, a grader and a forklift. Their manuals are public-domain US Army manuals downloaded from
archive.org.

With Docker:

```bash
docker build -t gms-maintenance .
docker run -p 10000:10000 -v gms-data:/data -e ADMIN_USERNAME=admin -e ADMIN_PASSWORD gms-maintenance
```

## Settings

All settings are environment variables. The app does not read `.env` files itself.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | none | The first admin account |
| `DATA_DIR` | `data` | Database, manuals and pictures. **Back this folder up** |
| `SECRET_KEY` | generated | Signs login cookies and encrypts saved API keys. If it changes, add the keys again |
| `COOKIE_SECURE` | `false` | Set to `true` behind HTTPS |
| `MAX_UPLOAD_MB` | `100` | Largest manual |
| `NVIDIA_API_KEY` | none | Used when no key is in use on the site |
| `NVIDIA_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | The model until an admin chooses another |
| `RATE_LIMIT_PER_MINUTE` | `12` | Questions per person |
| `RATE_LIMIT_PER_DAY` | `1000` | Questions from everyone together, to cap spend |
| `TRUSTED_PROXY_HOPS` | `0` | Reverse proxies in front of the app |

## Admin pages

**API keys** adds, switches and deletes NVIDIA keys, chooses the model, tests the connection, and shows how many
questions got no AI answer and why. Keys are encrypted in the database and never shown again.

**Context** sets what the AI is given with each question:

| Setting | Effect |
| --- | --- |
| Workshop rules | Text added to every question, such as units or sign-off rules |
| Sources per answer | How many manual extracts and fault records to send |
| How closely sources must match | Whether weak matches are used |
| Earlier messages to remember | How much of the chat is sent along |

The preview shows the sources, the full text and its approximate size for any vehicle, role and question. Notes
written on a vehicle are always included.

## Deploy on Render

1. Create the service from `render.yaml` and enter `ADMIN_PASSWORD` when asked.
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
| `maintbot/templates/landing.html`, `static/css/landing.css` | The public landing page, shown at `/` to visitors |
| `maintbot/chat.py`, `llm.py`, `views/assistant.py` | Prompt, NVIDIA client, chat page |
| `maintbot/settings.py`, `views/admin.py` | API keys, model and context settings |
| `knowledge/` | The bundled SY35U data and the list of sample vehicles |

Good to know:

- Only upload manuals you have the right to use. Most car and motorcycle manuals are copyrighted.
- Questions and the matching manual extracts are sent to NVIDIA to write the answer.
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
