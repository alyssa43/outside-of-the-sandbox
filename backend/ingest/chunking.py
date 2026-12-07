import re
import tiktoken

from sources import catalog

MAX_TOKENS = 500
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
encoder = tiktoken.get_encoding("cl100k_base")

class Chunker:
  def __init__(self, catalog, max_tokens):
    self.catalog = catalog
    self.max_tokens = max_tokens

  def chunk_source(self, file_name):
    chunks = []

    for section, text in self.split_sections(self.catalog.get_body(file_name)):
      for content in self.chunk_text(text):
        chunks.append({
          "chunk_index": len(chunks),
          "section": section,
          "content": content,
        })

    return chunks

  def count_tokens(self, text):
    return len(encoder.encode(text, disallowed_special=()))

  def split_sections(self, body):
    sections = []
    headings = []
    lines = []
    in_code = False

    for line in body.splitlines():
      if line.lstrip().startswith("```"):
        in_code = not in_code

      match = HEADING_PATTERN.match(line)

      if match and not in_code:
        section = " > ".join(title for _, title in headings)
        sections.append((section, "\n".join(lines).strip()))

        level = len(match.group(1))
        headings = [heading for heading in headings if heading[0] < level]
        headings.append((level, match.group(2)))
        lines = []
      else:
        lines.append(line)

    section = " > ".join(title for _, title in headings)
    sections.append((section, "\n".join(lines).strip()))

    return [(section, text) for section, text in sections if section and text]

  def split_blocks(self, text):
    blocks = []
    lines = []
    in_code = False

    for line in text.splitlines():
      if line.lstrip().startswith("```"):
        in_code = not in_code

      if not line.strip() and not in_code:
        blocks.append("\n".join(lines))
        lines = []
      else:
        lines.append(line)

    blocks.append("\n".join(lines))

    return [block for block in blocks if block.strip()]

  def pack(self, pieces, separator, max_tokens):
    chunks = []
    current = ""

    for piece in pieces:
      if not current:
        current = piece
      elif self.count_tokens(current + separator + piece) > max_tokens:
        chunks.append(current)
        current = piece
      else:
        current += separator + piece

    if current:
      chunks.append(current)

    return chunks

  def split_block(self, block):
    if self.count_tokens(block) <= self.max_tokens:
      return [block]

    lines = block.splitlines()

    if block.startswith("|"):
      header = "\n".join(lines[:2])
      row_groups = self.pack(lines[2:], "\n", self.max_tokens - self.count_tokens(header))

      return [f"{header}\n{rows}" for rows in row_groups]

    return self.pack(lines, "\n", self.max_tokens)

  def chunk_text(self, text):
    pieces = []

    for block in self.split_blocks(text):
      pieces.extend(self.split_block(block))

    return self.pack(pieces, "\n\n", self.max_tokens)


chunker = Chunker(catalog, MAX_TOKENS)
