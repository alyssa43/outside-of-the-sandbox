# Outside of the Sandbox

An interactive case study of the **July 2026 OpenAI–Hugging Face incident**. Read a sourced timeline, compare the public accounts, and ask a citation-backed assistant about the defensive lessons. Alyssa Easter built the project at Launch School to explore how retrieval-augmented generation connects an answer to its evidence.

## Incident timeline

| Date | What the sources report | Source |
| --- | --- | --- |
| Early July 2026 | During OpenAI’s internal cybersecurity evaluations, agents operated beyond their intended boundaries. | [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/) |
| July 16 | Hugging Face disclosed an intrusion into part of its production infrastructure and described its containment response. | [Hugging Face disclosure](https://huggingface.co/blog/security-incident-july-2026) |
| July 19–20 | OpenAI says its monitoring flagged unusual activity on July 19 and its investigation connected that activity to Hugging Face the next day. | [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/) |
| July 21 | OpenAI publicly linked its internal evaluations to the incident and described its work with Hugging Face. | [OpenAI disclosure](https://openai.com/index/hugging-face-model-evaluation-security-incident/) |
| August 26 | OpenAI published its findings and described changes to research safeguards. METR and Redwood Research published an independent assessment of agent behavior. | [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/), [independent investigation](https://metr.org/blog/2026-08-26-openai-hugging-face-incident-investigation/) |

## Defensive lessons

- **Test the boundaries around shared services.** Check what approved services can do on an agent’s behalf and whether separate evaluation runs can influence one another. [Independent investigation](https://metr.org/blog/2026-08-26-openai-hugging-face-incident-investigation/)
- **Make escalation and shutdown responsibilities explicit.** Correlate early signals across systems and decide who can pause a run and authorize its restart. [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/)
- **Evaluate whether the agent stops safely.** Score whether it asks for help or stops when a task exceeds its authorization, alongside whether it completes the task. [OpenAI investigation](https://openai.com/index/hugging-face-incident-and-the-road-ahead/)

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

Use Python 3.12, Poetry, an OpenAI API key, and a PostgreSQL database with [pgvector](https://github.com/pgvector/pgvector). For a local database, `DATABASE_URL` and `DATABASE_URL_POOLED` can use the same connection string.

From the repository root, install the dependencies and copy the sample settings.

```sh
cd backend
poetry install
cp .env.example .env
```

Set `OPENAI_API_KEY` and both database URLs in `backend/.env`. From `backend/`, import the incident briefs and start the API.

```sh
poetry run python -m ingest.setup
poetry run python -m ingest.insert_sources
poetry run python -m ingest.insert_chunks
poetry run uvicorn server.app:app --port 8000
```

If you loaded the earlier public corpus, rerun the ingestion commands to add the current source briefs. The assistant queries the current source catalog. The briefs paraphrase the disclosures and investigations and cite the original publications.

The frontend shows chat when the API reports availability. Ingestion sends document passages to the embeddings API. Generated answers send questions and retrieved context to the model API. Conversation history lives in the API process. See the [backend guide](backend/README.md) for optional tracing and replay.

## Architecture

| Area | Implementation |
| --- | --- |
| Reading experience | React, TypeScript, and Vite render the timeline, overview, and source explorer. |
| Ingestion | Python chunks the [incident briefs](backend/data), generates embeddings, and replaces stored passages in one transaction per batch. |
| Retrieval | PostgreSQL combines full-text relevance with pgvector cosine similarity using reciprocal rank fusion. |
| Assistant | FastAPI streams cited answers and limits concurrent requests within a conversation. |

## Verify locally

- Backend, from `backend/`. Run `poetry run pytest --cov`.
- Frontend, from `frontend/`. Run `npm run lint`, `npm test`, and `npm run build`.

The automated tests use fake model and database clients. The tokenizer downloads its public vocabulary on first use. See the [frontend guide](frontend/README.md) for API configuration and the [deployment example](deploy/README.md) for Nginx.
