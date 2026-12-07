"""Analyze the markdown files in backend/data and suggest a chunking strategy for each.

For every file (frontmatter and summary skipped) this script:
  1. measures size, heading structure, block types (paragraphs, lists, tables, code)
     and text quality problems (soft-wrapped lines, repeated page furniture, ...)
  2. simulates three chunkers (fixed-size, recursive, structure-aware) and scores them
  3. prints a recommended strategy with the reasons behind it

Usage (from backend/):
  python ingest/analyze_chunks.py
  python ingest/analyze_chunks.py --target 400 --file openai-findings.md
  python ingest/analyze_chunks.py --json > report.json
"""

import argparse
import json
import re
import statistics
from collections import Counter
from pathlib import Path

try:
  import tiktoken

  _encoder = tiktoken.get_encoding("cl100k_base")

  def count_tokens(text):
    return len(_encoder.encode(text, disallowed_special=()))

  TOKENIZER = "tiktoken cl100k_base"
except ImportError:
  def count_tokens(text):
    return max(1, len(text) // 4)

  TOKENIZER = "estimate (chars / 4)"

DATA_DIR = Path(__file__).parent.parent / "data"

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
LIST_RE = re.compile(r"^\s*([-*•●○]|\d+[.)])\s+")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z“\"(\[])")
ZERO_WIDTH_RE = re.compile("[​‌‍﻿]")
CLEAN_END = set(".!?:;\"”’)]`*|")


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

def read_body(path):
  """Return the markdown after the frontmatter (the block between the first two ___ lines)."""
  lines = path.read_text(encoding="utf-8").splitlines()
  delimiters = [i for i, line in enumerate(lines) if line.strip() == "___"]
  start = delimiters[1] + 1 if len(delimiters) >= 2 else 0
  return "\n".join(lines[start:]).strip("\n")


def parse_blocks(body):
  """Split markdown into blocks: heading, code, table, list, quote, paragraph.

  Fenced code and tables are kept whole; everything else is separated by blank lines.
  Headings inside code fences are not treated as headings.
  """
  blocks = []
  lines = body.split("\n")
  i = 0

  def add(kind, chunk_lines, **extra):
    blocks.append({"type": kind, "text": "\n".join(chunk_lines), **extra})

  while i < len(lines):
    line = lines[i]

    if not line.strip():
      i += 1
      continue

    if line.lstrip().startswith("```"):
      j = i + 1
      while j < len(lines) and not lines[j].lstrip().startswith("```"):
        j += 1
      add("code", lines[i:j + 1])
      i = j + 1
      continue

    heading = HEADING_RE.match(line)
    if heading:
      add("heading", [line], level=len(heading.group(1)), title=heading.group(2))
      i += 1
      continue

    if line.lstrip().startswith("|"):
      j = i
      while j < len(lines) and lines[j].lstrip().startswith("|"):
        j += 1
      add("table", lines[i:j])
      i = j
      continue

    # paragraph / list / quote: runs until a blank line, heading, fence or table
    j = i
    while j < len(lines) and lines[j].strip():
      if j > i and (HEADING_RE.match(lines[j]) or lines[j].lstrip().startswith(("```", "|"))):
        break
      j += 1
    kind = "list" if LIST_RE.match(line) else "quote" if line.startswith(">") else "paragraph"
    add(kind, lines[i:j])
    i = j

  for block in blocks:
    block["tokens"] = count_tokens(block["text"])
  return blocks


def build_sections(blocks):
  """Group blocks under their nearest heading. Each section covers text up to the next heading."""
  sections = [{"title": "(preamble)", "path": [], "level": 0, "blocks": []}]
  stack = []
  for block in blocks:
    if block["type"] == "heading":
      while stack and stack[-1][0] >= block["level"]:
        stack.pop()
      stack.append((block["level"], block["title"]))
      sections.append({
        "title": block["title"],
        "path": [title for _, title in stack],
        "level": block["level"],
        "blocks": [],
      })
    else:
      sections[-1]["blocks"].append(block)
  for section in sections:
    section["tokens"] = sum(b["tokens"] for b in section["blocks"])
  return [s for s in sections if s["blocks"] or s["level"]]


# --------------------------------------------------------------------------- #
# File profile
# --------------------------------------------------------------------------- #

def percentile(values, pct):
  if not values:
    return 0
  ordered = sorted(values)
  return ordered[min(len(ordered) - 1, int(len(ordered) * pct))]


def summarize(values):
  if not values:
    return {"min": 0, "median": 0, "p90": 0, "max": 0}
  return {
    "min": min(values),
    "median": int(statistics.median(values)),
    "p90": percentile(values, 0.9),
    "max": max(values),
  }


def profile_file(body, blocks, sections, target):
  total_tokens = count_tokens(body)
  by_type = Counter()
  tokens_by_type = Counter()
  for block in blocks:
    by_type[block["type"]] += 1
    tokens_by_type[block["type"]] += block["tokens"]
  content_tokens = sum(tokens_by_type.values()) or 1

  headings = [b for b in blocks if b["type"] == "heading"]
  heading_levels = Counter(b["level"] for b in headings)
  section_tokens = [s["tokens"] for s in sections]

  paragraphs = [b for b in blocks if b["type"] == "paragraph"]
  soft_wrapped = [b for b in paragraphs if "\n" in b["text"]]
  para_tokens = [b["tokens"] for b in paragraphs]

  # a paragraph that stops mid-sentence and is continued (lowercase) by the next one was split by conversion
  fragmented = sum(
    1 for a, b in zip(blocks, blocks[1:])
    if a["type"] == "paragraph" and b["type"] == "paragraph"
    and a["text"].rstrip()[-1] not in CLEAN_END and b["text"][:1].islower()
  )

  # lines repeated many times outside tables/code are usually page furniture
  line_counts = Counter(
    line.strip()
    for b in blocks
    if b["type"] in ("paragraph", "heading", "quote")
    for line in b["text"].split("\n")
    if 8 <= len(line.strip()) <= 200
  )
  repeated = [(line, n) for line, n in line_counts.most_common(5) if n >= 3]

  return {
    "chars": len(body),
    "tokens": total_tokens,
    "lines": body.count("\n") + 1,
    "blocks": dict(by_type),
    "token_share": {k: round(v / content_tokens, 3) for k, v in tokens_by_type.items()},
    "heading_levels": dict(sorted(heading_levels.items())),
    "heading_count": len(headings),
    "tokens_per_heading": total_tokens // max(1, len(headings)),
    "section_tokens": summarize(section_tokens),
    "oversized_sections": sum(1 for t in section_tokens if t > target * 1.25),
    "tiny_sections": sum(1 for t in section_tokens if t < target * 0.25),
    "section_count": len(sections),
    "paragraph_tokens": summarize(para_tokens),
    "giant_paragraphs": sum(1 for t in para_tokens if t > target),
    "soft_wrapped_paragraphs": len(soft_wrapped),
    "soft_wrapped_share": round(len(soft_wrapped) / max(1, len(paragraphs)), 3),
    "fragmented_paragraphs": fragmented,
    "fragmented_share": round(fragmented / max(1, len(paragraphs)), 3),
    "zero_width_chars": len(ZERO_WIDTH_RE.findall(body)),
    "repeated_lines": repeated,
    "largest_sections": sorted(
      ({"title": s["title"], "tokens": s["tokens"]} for s in sections),
      key=lambda s: -s["tokens"],
    )[:5],
  }


# --------------------------------------------------------------------------- #
# Candidate chunkers
# --------------------------------------------------------------------------- #

def chunk_fixed(body, target, overlap_ratio=0.1):
  """Sliding window over characters, sized so a window is ~target tokens."""
  chars_per_token = max(1, len(body)) / max(1, count_tokens(body))
  size = int(target * chars_per_token)
  step = max(1, int(size * (1 - overlap_ratio)))
  return [body[i:i + size] for i in range(0, len(body), step) if body[i:i + size].strip()]


def split_text(text, target, separators=("\n\n", "\n", None, " ")):
  """Recursively split text on the coarsest separator that gets pieces under target tokens.

  A separator of None means sentence boundaries.
  """
  if count_tokens(text) <= target:
    return [text]
  if not separators:
    half = len(text) // 2
    return split_text(text[:half], target, ()) + split_text(text[half:], target, ())

  separator, rest = separators[0], separators[1:]
  if separator is None:
    parts = SENTENCE_RE.split(text)
    joiner = " "
  else:
    parts = text.split(separator)
    joiner = separator
  if len(parts) == 1:
    return split_text(text, target, rest)

  pieces = []
  for part in parts:
    pieces.extend(split_text(part, target, rest) if count_tokens(part) > target else [part])
  return merge_pieces(pieces, target, joiner)


def merge_pieces(pieces, target, joiner):
  chunks, current, current_tokens = [], [], 0
  joiner_tokens = count_tokens(joiner)
  for piece in pieces:
    tokens = count_tokens(piece)
    if current and current_tokens + tokens + joiner_tokens > target:
      chunks.append(joiner.join(current))
      current, current_tokens = [], 0
    current.append(piece)
    current_tokens += tokens + joiner_tokens
  if current:
    chunks.append(joiner.join(current))
  return chunks


def chunk_recursive(body, target):
  return [c for c in split_text(body, target) if c.strip()]


def split_table(block, target):
  """Split an oversized table by rows, repeating the header row in every piece."""
  rows = block["text"].split("\n")
  header = rows[:2] if len(rows) > 2 and set(rows[1].replace("|", "").strip()) <= set("-: ") else rows[:1]
  pieces, current = [], list(header)
  for row in rows[len(header):]:
    if len(current) > len(header) and count_tokens("\n".join(current + [row])) > target:
      pieces.append("\n".join(current))
      current = list(header)
    current.append(row)
  if len(current) > len(header):
    pieces.append("\n".join(current))
  return pieces


def split_block(block, target):
  if block["type"] == "table":
    return split_table(block, target)
  if block["type"] == "code":
    return split_text(block["text"], target, ("\n", " "))
  return split_text(block["text"], target)


def chunk_structure(blocks, target, min_tokens):
  """Heading-aware packing: tables/code/lists stay whole where they fit, chunks start at
  headings once they hold at least min_tokens, and each chunk carries its heading breadcrumb."""
  chunks = []
  path = []
  current, current_tokens, current_path = [], 0, []

  def flush():
    nonlocal current, current_tokens
    if current:
      breadcrumb = " > ".join(current_path)
      body = "\n\n".join(current)
      chunks.append(f"[{breadcrumb}]\n{body}" if breadcrumb else body)
    current, current_tokens = [], 0

  for block in blocks:
    if block["type"] == "heading":
      while path and path[-1][0] >= block["level"]:
        path.pop()
      path.append((block["level"], block["title"]))
      if current_tokens >= min_tokens:
        flush()
      if not current:
        current_path = [title for _, title in path]
      current.append(block["text"])
      current_tokens += block["tokens"]
      continue

    pieces = split_block(block, target) if block["tokens"] > target else [block["text"]]
    for piece in pieces:
      tokens = count_tokens(piece)
      if current and current_tokens + tokens > target:
        flush()
        current_path = [title for _, title in path]
      if not current:
        current_path = [title for _, title in path]
      current.append(piece)
      current_tokens += tokens
  flush()
  return chunks


def ends_cleanly(chunk):
  stripped = chunk.rstrip()
  if not stripped:
    return True
  last_line = stripped.split("\n")[-1]
  return stripped[-1] in CLEAN_END or bool(LIST_RE.match(last_line)) or bool(HEADING_RE.match(last_line))


def evaluate(chunks, target, min_tokens):
  """Score a chunk list: size distribution plus how often it cuts through sentences or structures."""
  sizes = [count_tokens(c) for c in chunks]
  broken_code = sum(1 for c in chunks if c.count("```") % 2)
  # a chunk that opens on a table body row (no header/separator) means a table was cut
  cut_tables = sum(
    1 for c in chunks
    if c.lstrip().startswith("|") and len(c.split("\n")) > 1 and not re.match(r"^\s*\|.*\|\s*\n\s*\|[\s:|-]+\|", c)
  )
  mid_sentence = sum(1 for c in chunks if not ends_cleanly(c))
  too_small = sum(1 for s in sizes if s < min_tokens)
  too_big = sum(1 for s in sizes if s > target * 1.25)
  n = max(1, len(chunks))
  score = 100 - 100 * (0.35 * mid_sentence / n + 0.25 * too_small / n + 0.2 * too_big / n) \
    - 5 * min(broken_code + cut_tables, 10)
  return {
    "chunks": len(chunks),
    "tokens": summarize(sizes),
    "mid_sentence_pct": round(100 * mid_sentence / n, 1),
    "too_small_pct": round(100 * too_small / n, 1),
    "too_big_pct": round(100 * too_big / n, 1),
    "broken_code_blocks": broken_code,
    "cut_tables": cut_tables,
    "score": round(score, 1),
  }


# --------------------------------------------------------------------------- #
# Recommendation
# --------------------------------------------------------------------------- #

def recommend(profile, results, target):
  best = max(results, key=lambda name: results[name]["score"])
  reasons, prep = [], []
  shares = profile["token_share"]

  if profile["tokens"] <= target * 3:
    reasons.append(
      f"the whole document is only {profile['tokens']:,} tokens (~{profile['tokens'] / target:.1f} chunks): "
      "little to gain from heading-based splitting, so simple paragraph packing is enough"
    )

  if profile["heading_count"] and profile["tokens_per_heading"] <= target * 3:
    reasons.append(
      f"{profile['heading_count']} headings (~{profile['tokens_per_heading']} tokens each), "
      "so sections are natural units and worth keeping as chunk boundaries"
    )
  elif profile["heading_count"]:
    reasons.append(
      f"only {profile['heading_count']} headings for {profile['tokens']:,} tokens "
      f"(~{profile['tokens_per_heading']:,} per heading): headings alone are too coarse, "
      "sections must be split further"
    )
  else:
    reasons.append("no headings: there is no structure to lean on")

  if profile["oversized_sections"]:
    reasons.append(
      f"{profile['oversized_sections']} of {profile['section_count']} sections exceed {int(target * 1.25)} tokens "
      "and need a secondary split on paragraphs/sentences"
    )
  if profile["tiny_sections"] > profile["section_count"] * 0.3:
    reasons.append(
      f"{profile['tiny_sections']} sections are under {int(target * 0.25)} tokens: merge small neighbours "
      "so chunks don't become too fragmentary to embed well"
    )
  if shares.get("table", 0) >= 0.2:
    reasons.append(
      f"tables are {shares['table']:.0%} of the content: keep each table whole (or split by row groups "
      "with the header repeated) and prepend the section heading/caption"
    )
  if shares.get("code", 0) >= 0.1:
    reasons.append(
      f"code blocks are {shares['code']:.0%} of the content: never split a fenced block mid-way, "
      "and keep the sentence that introduces it in the same chunk"
    )
  if shares.get("list", 0) >= 0.2:
    reasons.append(f"lists are {shares['list']:.0%} of the content: keep a list with its lead-in sentence")
  if profile["giant_paragraphs"]:
    reasons.append(
      f"{profile['giant_paragraphs']} paragraphs are longer than {target} tokens on their own; "
      "split them at sentence boundaries"
    )

  if profile["soft_wrapped_share"] >= 0.1:
    prep.append(
      f"{profile['soft_wrapped_share']:.0%} of paragraphs contain hard line breaks "
      "(PDF-conversion artifacts): join wrapped lines before chunking"
    )
  if profile["fragmented_share"] >= 0.05:
    prep.append(
      f"{profile['fragmented_paragraphs']} paragraphs ({profile['fragmented_share']:.0%}) end mid-sentence and continue "
      "in the next block: merge them first, otherwise every strategy will cut sentences in half"
    )
  if profile["zero_width_chars"]:
    prep.append(f"strip {profile['zero_width_chars']} zero-width characters")
  if profile["repeated_lines"]:
    sample = "; ".join(f"“{line[:50]}” x{n}" for line, n in profile["repeated_lines"][:2])
    prep.append(f"remove repeated page furniture: {sample}")

  strategy = {
    "structure": "Structure-aware (split on headings, then pack/split to size, prepend heading breadcrumb)",
    "recursive": "Recursive character/paragraph splitting with ~10-15% overlap",
    "fixed": "Fixed-size sliding window with ~10-15% overlap",
  }[best]
  return {"best": best, "strategy": strategy, "reasons": reasons, "preprocessing": prep}


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #

def analyze(path, target):
  body = read_body(path)
  blocks = parse_blocks(body)
  sections = build_sections(blocks)
  min_tokens = int(target * 0.25)

  profile = profile_file(body, blocks, sections, target)
  candidates = {
    "fixed": chunk_fixed(body, target),
    "recursive": chunk_recursive(body, target),
    "structure": chunk_structure(blocks, target, min_tokens),
  }
  results = {name: evaluate(chunks, target, min_tokens) for name, chunks in candidates.items()}
  return {
    "file": path.name,
    "profile": profile,
    "simulations": results,
    "recommendation": recommend(profile, results, target),
  }


def print_report(report, target):
  p, rec = report["profile"], report["recommendation"]
  print("=" * 78)
  print(report["file"])
  print("=" * 78)
  print(f"Size:      {p['tokens']:,} tokens, {p['chars']:,} chars, {p['lines']:,} lines")
  blocks = ", ".join(f"{k} {v}" for k, v in sorted(p["blocks"].items(), key=lambda kv: -kv[1]))
  print(f"Blocks:    {blocks}")
  share = ", ".join(f"{k} {v:.0%}" for k, v in sorted(p["token_share"].items(), key=lambda kv: -kv[1]) if v >= 0.01)
  print(f"Tokens by: {share}")
  levels = ", ".join(f"H{k}: {v}" for k, v in p["heading_levels"].items()) or "none"
  print(f"Headings:  {p['heading_count']} ({levels})")
  s, para = p["section_tokens"], p["paragraph_tokens"]
  print(f"Sections:  {p['section_count']}  tokens min/median/p90/max = {s['min']}/{s['median']}/{s['p90']}/{s['max']}")
  print(f"Paragraphs: tokens min/median/p90/max = {para['min']}/{para['median']}/{para['p90']}/{para['max']}")
  print("Largest sections: " + "; ".join(f"{x['title'][:40]} ({x['tokens']:,})" for x in p["largest_sections"][:3]))

  print(f"\nSimulated chunkers (target {target} tokens):")
  header = f"  {'strategy':<10} {'chunks':>6} {'median':>6} {'max':>6} {'mid-sent%':>9} {'small%':>7} {'big%':>6} {'cut':>4} {'score':>6}"
  print(header)
  for name, r in report["simulations"].items():
    cut = r["broken_code_blocks"] + r["cut_tables"]
    marker = " <-" if name == rec["best"] else ""
    print(
      f"  {name:<10} {r['chunks']:>6} {r['tokens']['median']:>6} {r['tokens']['max']:>6} "
      f"{r['mid_sentence_pct']:>9} {r['too_small_pct']:>7} {r['too_big_pct']:>6} {cut:>4} {r['score']:>6}{marker}"
    )

  print(f"\nRecommended: {rec['strategy']}")
  for reason in rec["reasons"]:
    print(f"  - {reason}")
  if rec["preprocessing"]:
    print("Clean first:")
    for item in rec["preprocessing"]:
      print(f"  - {item}")
  print()


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="directory containing the .md files")
  parser.add_argument("--target", type=int, default=512, help="target chunk size in tokens (default 512)")
  parser.add_argument("--file", help="analyze a single file name")
  parser.add_argument("--json", action="store_true", help="print the full report as JSON")
  args = parser.parse_args()

  paths = sorted(args.data_dir.glob("*.md"))
  if args.file:
    paths = [p for p in paths if p.name == args.file]
  if not paths:
    raise SystemExit(f"No markdown files found in {args.data_dir}")

  reports = [analyze(path, args.target) for path in paths]

  if args.json:
    print(json.dumps(reports, indent=2))
    return

  print(f"Token counting: {TOKENIZER}\n")
  for report in reports:
    print_report(report, args.target)


if __name__ == "__main__":
  main()
