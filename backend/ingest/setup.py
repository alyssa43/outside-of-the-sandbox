"""Creates the database schema. Run from backend/: python -m ingest.setup"""

from pathlib import Path

from db.database import database

SCHEMA_PATH = Path(__file__).parent / "schema.sql"

if __name__ == "__main__":
  database.create_schema(SCHEMA_PATH.read_text(encoding="utf-8"))
  print("Database schema created successfully.")
