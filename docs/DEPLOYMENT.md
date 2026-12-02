# Deployment

## Render (free web service)

1. Push the repository to GitHub.
2. In Render: **New → Blueprint**, select the repository. `render.yaml` creates one Docker web service, `bankquery-ai`.
3. Optional: set `OPENAI_API_KEY` (and `OPENAI_MODEL` / `OPENAI_BASE_URL` for any OpenAI-compatible API) as a
   secret in the dashboard. Without it, the service answers from the verified query library.
4. Wait for the build (Node builds the UI, pip installs the API, the database is generated in about 2 s).
5. Open the service URL. The health check is `/api/health`.

What runs: one Uvicorn process serving the API and the React build on `$PORT`, the read-only database baked into
the image, and the history database in `/tmp/bankquery-state`.

Free-tier behaviour:

* The service sleeps after about 15 minutes without traffic; the first request afterwards takes a while.
* History is in `/tmp` and is lost on restart. For persistence, attach a disk and point `BANKQUERY_STATE_DIR` at it.
* Memory is small: the API process peaked at about 140 MB (Windows working set) after some 30 mixed library, LLM
  and CSV requests in local testing. CI runs the container with `--memory=512m`.
* With a hosted model, every question sends the schema, glossary, three example questions and the user's question
  to that provider. No result rows are sent to the model.

## Docker

```bash
docker build -t bankquery-ai .
docker run -p 8000:8000 bankquery-ai                                   # library mode unless a model is reachable
docker run -p 8000:8000 -e LLM_PROVIDER=ollama \
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434 bankquery-ai    # with Ollama on the host
docker run -p 8000:8000 -e OPENAI_API_KEY=... bankquery-ai             # with an OpenAI-compatible API
```

The image:

* builds the React app in `node:20-alpine` and copies only `dist/` into `python:3.12-slim`;
* generates the synthetic database at build time (deterministic; content hash checked in CI);
* makes `data/bank.db` owned by root, mode `0444`, in a `0555` directory, and runs as uid 1000, so the app user
  cannot write the database even if every other control failed;
* has a health check that calls `/api/health`.

## Local development

```bash
python -m bankquery.data_gen
uvicorn api.main:app --port 8300 --reload      # API
cd frontend && npm run dev                     # UI on http://localhost:5173, proxies /api to :8300
```

With Ollama running and `llama3.2:3b` pulled, `LLM_PROVIDER=auto` picks it up at startup. The header shows which
SQL source is active.

## CI

`.github/workflows/ci.yml` has three jobs:

1. **lint and tests**: `ruff check .` and `pytest -q` (no model needed; the pipeline tests use a scripted fake model).
2. **library evaluation reproduces**: regenerates the database, checks its content hash, runs the test set in library mode
   and compares aggregates and every question's status, correctness and SQL with `eval/results/test_library.json`.
3. **docker end-to-end**: builds the image, runs it with `--memory=512m`, waits for health, asks a question, checks
   a refusal and two blocks, checks a row count, downloads a CSV, loads the UI, and verifies the database file is
   not writable inside the container.

The LLM-mode results are not reproduced in CI (no model in the runner). They are committed with the model name
and configuration in each result file.

## Checklist before a public deployment

- [ ] Secrets only in the host's secret store (`OPENAI_API_KEY` is `sync: false` in `render.yaml`).
- [ ] Rate limit appropriate for the plan (`BANKQUERY_RATE_LIMIT`).
- [ ] The disclaimer is visible in the footer and on the How it works page.
- [ ] If a hosted model is used, its data-handling terms are acceptable for the schema and questions being sent.
