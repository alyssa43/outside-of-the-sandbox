# Outside of the Sandbox

An interactive, fictional case study about AI agent containment. Read the timeline, inspect the documents behind it, or ask an assistant for a streamed answer with citations. Alyssa Easter built the project at Launch School to explore how retrieval-augmented generation connects an answer to its evidence.

## Run the case study

You need Node.js 22.12 or later. The timeline, overview, and source explorer work with the frontend alone.

```sh
git clone https://github.com/alyssa43/outside-of-the-sandbox.git
cd outside-of-the-sandbox/frontend
npm ci
npm run dev
```

Open `http://localhost:5173`.

## Enable the assistant

Use Python 3.12, Poetry, an OpenAI API key, and a PostgreSQL database with [pgvector](https://github.com/pgvector/pgvector). Use a fresh database for the bundled fictional documents. The sample environment file lists the settings. For a local database, `DATABASE_URL` and `DATABASE_URL_POOLED` can use the same connection string.

From the repository root:

```sh
cd backend
poetry install
cp .env.example .env
```

Set `OPENAI_API_KEY` and both database URLs in `backend/.env`. From `backend/`, load the corpus and start the API:

```sh
poetry run python -m ingest.setup
poetry run python -m ingest.insert_sources
poetry run python -m ingest.insert_chunks
poetry run uvicorn server.app:app --port 8000
```

The frontend shows the chat controls when the backend reports availability. Ingestion sends the bundled passages to the embeddings API. Generated answers send questions and retrieved context to the model API. Chat history lives in the API process. The optional tracing and replay integrations are described in [the backend guide](backend/README.md).

## Architecture

| Area | Implementation |
| --- | --- |
| Reading experience | React, TypeScript, and Vite render the timeline, overview, and linked source explorer. |
| Ingestion | Python chunks the [fictional source documents](backend/data), generates embeddings, and replaces the stored passages for each imported source in one transaction. |
| Retrieval | PostgreSQL combines full-text relevance with pgvector cosine similarity using reciprocal rank fusion. |
| Assistant | FastAPI streams answers with links to evidence, keeps per-conversation history, and limits concurrent requests within a conversation. |

## Verify locally

- Backend, from `backend/`: `poetry run pytest --cov`
- Frontend, from `frontend/`: `npm run lint`, `npm test`, and `npm run build`

The automated tests use fake model and database clients. The tokenizer downloads its public vocabulary on first use. See the [frontend guide](frontend/README.md) for alternate API URLs and the [deployment example](deploy/README.md) for running behind Nginx.

The exercise brief, response notes, and control review were written for this fictional case study. They make no claims about a real incident.
