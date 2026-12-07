"""Chunks, embeds, and replaces the passages for each loaded source.
Run from backend/: python -m ingest.insert_chunks"""

from db.database import database
from embeddings import embedder
from ingest.chunking import chunker
from sources import catalog


def insert_chunks(file_names):
  # Embed everything first so the slow OpenAI calls happen outside the database
  # transaction, then insert all chunks at once so a failure leaves nothing behind.
  rows = []
  counts = {}

  for file_name in file_names:
    source_id = catalog.get_metadata(file_name)["source_id"]
    chunks = chunker.chunk_source(file_name)
    texts = [f"{chunk['section']}\n\n{chunk['content']}" for chunk in chunks]
    embeddings = embedder.embed(texts) if texts else []
    if len(embeddings) != len(chunks):
      raise ValueError(f"Expected {len(chunks)} embeddings for {source_id}, got {len(embeddings)}")

    rows.extend((source_id, chunk, embedding) for chunk, embedding in zip(chunks, embeddings))
    counts[source_id] = len(chunks)

  database.replace_chunks(list(counts), rows)

  for source_id, count in counts.items():
    print(f"Inserted {count} chunks for {source_id}")


if __name__ == "__main__":
  insert_chunks(catalog.file_names)
