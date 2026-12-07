CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS sources (
  id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_id TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  publisher TEXT NOT NULL,
  date_published DATE NOT NULL,
  url TEXT NOT NULL,
  summary TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    chunk_index INTEGER NOT NULL,
    section TEXT,
    content TEXT NOT NULL,
    embedding VECTOR(1536),
    content_tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', coalesce(section, '') || ' ' || content)) STORED,

    UNIQUE (source_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS chunks_content_fts ON chunks USING GIN (content_tsv);
