"""Inserts each source's metadata and summary. Run from backend/: python -m ingest.insert_sources"""

from db.database import database
from sources import catalog


def insert_sources(file_names):
  sources = [catalog.get_metadata(file_name) for file_name in file_names]
  database.insert_sources(sources)

  for source in sources:
    print(f"Inserted {source['source_id']}")


if __name__ == "__main__":
  insert_sources(catalog.file_names)
