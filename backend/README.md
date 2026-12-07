# Backend

The FastAPI service streams citation-backed answers about the July 2026 OpenAI–Hugging Face incident. From this directory, install the locked dependencies with `poetry install` and start the process with `poetry run uvicorn server.app:app --port 8000`.

## Configure the assistant

Copy [`.env.example`](.env.example) to `.env`. Set `OPENAI_API_KEY`, `DATABASE_URL` for ingestion, and `DATABASE_URL_POOLED` for the API. Both database URLs can point at the same local PostgreSQL database with pgvector installed. If you loaded the earlier public corpus, rerun these ingestion commands. The assistant searches the current source catalog, so earlier passages can remain in the database without appearing in new searches.

Run the following commands from `backend/`.

```sh
poetry run python -m ingest.setup
poetry run python -m ingest.insert_sources
poetry run python -m ingest.insert_chunks
```

Set `ALLOWED_ORIGINS` if the frontend runs at an origin other than the local Vite defaults. Run one uvicorn worker because the session store, request limiter, and database availability state live in memory.

## How a question flows

1. `server/routes/chat.py` checks availability and rate limits, then claims the conversation for the duration of the stream.
2. `assistant/retrieval.py` embeds the query. PostgreSQL ranks document passages by cosine similarity and full-text relevance and combines the rankings with reciprocal rank fusion.
3. The assistant attaches source summaries and citation links to the passages. The model streams an answer and can consult two allowlisted NIST references for defensive background.
4. The session retains the completed turn and summarizes older turns as needed. Suggested questions stream prepared answers and also enter the conversation history.

`GET /health` checks the process. `GET /health/db` checks the database connection. `GET /assistant/status` reports whether the frontend should show chat. `POST /chat` streams plain text.

## Optional observability

Raindrop tracing is off by default. It requires `TRACING_ENABLED=true` and `RAINDROP_API_KEY`. When enabled, it sends chat text, selected source context, and model and tool spans to the configured project.

Kitaru recording is also off by default. Set both `KITARU_API_URL` and `KITARU_API_KEY` to record chat text, model calls, and tool results for replay. Version 2 recordings can be replayed with the `kitaru_replay` module from this directory and a configured Kitaru worker. Replay requires model credentials and uses the worker's configured model allowlist. Keep both integrations off unless you intend to send application data to them.

## Tests

Run `poetry run pytest --cov`. The suite uses fake model and database clients. The tokenizer package downloads its public vocabulary on first use and caches it locally. A few tests use loopback sockets to exercise local connection failures.
