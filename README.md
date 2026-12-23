# SY35U maintenance assistant

A chatbot that helps operators and technicians find and fix faults on the SANY SY35U mini excavator.
It searches a set of fault records, answers with step-by-step guidance, and cites the records it used.

- **Cited answers.** Every `[1]` opens the record behind it. The model is told not to invent figures.
- **Works without a model.** With no API key, or if the model fails, it answers straight from the records.
- **Faults by system.** Pick a part of the machine in the picture to see its known faults.
- **Bring your own manuals.** Drop PDF, Markdown or text files into `knowledge/manuals`.
- **Small.** No PyTorch and no database.

## Run it

Needs Python 3.12 or later.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export GEMINI_API_KEY=...   # optional, from https://aistudio.google.com/apikey
python main.py              # http://localhost:10000
```

With Docker: `docker build -t sy35u . && docker run -p 10000:10000 -e GEMINI_API_KEY sy35u`

## Settings

All settings are environment variables. `.env.example` lists them; the app does not read `.env` files itself.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | none | Turns on Gemini answers |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Which Gemini model to use |
| `WEB_SEARCH` | `true` | Offers Google Search grounding (Gemini only) |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | none | Any OpenAI-compatible endpoint, used when there is no Gemini key |
| `RATE_LIMIT_PER_MINUTE` | `12` | Questions per visitor |
| `RATE_LIMIT_PER_DAY` | `1000` | Questions from all visitors together, to cap spend |
| `TRUSTED_PROXY_HOPS` | `0` | Reverse proxies in front of the app, used to find the visitor's address |
| `KNOWLEDGE_DIR`, `CACHE_DIR` | in the repository | Where to read knowledge and keep vectors |

## Deploy on Render

`render.yaml` has everything except the key: set `GEMINI_API_KEY` in the Render dashboard.
For a service that was not created from the blueprint, copy the build command, start command and
`PYTHON_VERSION` from that file into its settings.

Rate limits are kept in memory, so run one worker. To run several, move them to a shared store such as Redis.

## How it works

```
question ─► embeddings (MiniLM, ONNX) ─┐
         └► keywords (BM25) ───────────┴► merge ─► drop unrelated ─► prompt ─► model ─► streamed answer
```

| Path | What it does |
| --- | --- |
| `maintbot/knowledge.py` | Loads and checks fault records, splits manuals into extracts |
| `maintbot/embedder.py`, `retrieval.py` | Embeddings and hybrid search |
| `maintbot/llm.py` | Gemini and OpenAI-compatible streaming clients |
| `maintbot/chat.py` | Prompt, fallback answers, event stream |
| `maintbot/web.py` | Routes, validation, security headers |
| `knowledge/faults.json` | The fault records |

Questions written in a non-Latin script are translated to English by the model before searching.

### API

`POST /api/chat` takes `{"messages": [{"role": "user", "content": "..."}], "web": false}` and returns
server-sent events: `sources`, `token` (repeated), optionally `web` or `error`, then `done`.
`GET /api/faults` lists the records and `GET /healthz` reports status.

## Improve the knowledge

There are 21 fault records, so this is where work pays off most.

1. Add records to `knowledge/faults.json`, or manuals to `knowledge/manuals`.
2. Run `python -m maintbot.ingest` to check and index them. Duplicates and missing fields are rejected.
3. Add real questions to `evals/retrieval.json` and run `python -m evals.run`.

## Develop

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check . && pytest
```

`scripts/export_embedder.py` rebuilds the ONNX model from the original weights.

## Limits

Answers are guidance, not a replacement for the SY35U manual or a qualified technician.
