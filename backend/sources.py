from pathlib import Path

import yaml

DATA_DIR = Path(__file__).parent / "data"

CITATION_LABELS = {
  "hugging-face-disclosure": "Hugging Face disclosure",
  "openai-disclosure": "OpenAI disclosure",
  "openai-findings": "OpenAI investigation",
  "metr-investigation": "METR and Redwood Research",
}
SOURCE_FILES = [f"{source_id}.md" for source_id in CITATION_LABELS]


class SourceCatalog:
  def __init__(self, data_dir, file_names, citation_labels):
    self.data_dir = data_dir
    self.file_names = file_names
    self.citation_labels = citation_labels

  def _split_file(self, file_name):
    # Each source file is: ___ frontmatter ___ body
    with open(self.data_dir / file_name, "r", encoding="utf-8") as file:
      _, frontmatter, body = file.read().split("___", 2)

    return frontmatter, body

  def get_metadata(self, file_name):
    frontmatter, _ = self._split_file(file_name)
    cleaned_frontmatter = "\n".join(line.rstrip().rstrip(",") for line in frontmatter.splitlines())

    return yaml.safe_load(cleaned_frontmatter)

  def get_body(self, file_name):
    _, body = self._split_file(file_name)

    return body.strip()

  def get_url(self, source_id):
    return self.get_metadata(f"{source_id}.md")["url"]

  def citation(self, source_id, url, fallback_label=None):
    # The ready-made markdown link the model copies into its answer
    label = self.citation_labels.get(source_id, fallback_label)

    return f"[{label} ↗]({url})"


catalog = SourceCatalog(DATA_DIR, SOURCE_FILES, CITATION_LABELS)
