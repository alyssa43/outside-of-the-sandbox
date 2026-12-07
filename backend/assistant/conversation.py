import logging

import tiktoken


SUMMARY_TOKEN_THRESHOLD = 10_000

# How many of the most recent turns (1 turn = 1 user message + 1 assistant reply) to
# leave untouched whenever a summarization happens.
TURNS_TO_KEEP_AFTER_SUMMARY = 2

logger = logging.getLogger(__name__)


class ConversationHistory:
  """Stores prior chat turns and periodically compresses old ones into a summary so the
  LLM keeps memory of the conversation without the transcript growing unbounded."""

  def __init__(self, summarizer):
    # Anything with a summarize(messages) method; the LanguageModel in assistant/llm.py
    self.summarizer = summarizer
    self.messages = []

  def add_user_message(self, content):
    self.messages.append({"role": "user", "content": content})

  def add_assistant_message(self, content):
    self.messages.append({"role": "assistant", "content": content})

  def record_turn(self, question, answer):
    """Saves a finished question/answer pair, then compresses older turns if needed.
    Called only after the answer's last chunk has been sent, so it must never raise: a
    failed summary would otherwise turn an answer the reader already has into an error.
    If summarizing fails, the history stays uncompressed and the next turn tries again."""
    self.add_user_message(question)
    self.add_assistant_message(answer)

    try:
      self.compress_if_needed()
    except Exception:
      logger.exception("Could not summarize conversation history; keeping it uncompressed for now")

  def user_questions(self):
    return [message["content"] for message in self.messages if message["role"] == "user"]

  def as_messages(self):
    return list(self.messages)

  def token_count(self):
    encoding = tiktoken.get_encoding("cl100k_base")
    return sum(len(encoding.encode_ordinary(message["content"])) for message in self.messages)

  def compress_if_needed(self):
    messages_to_keep = TURNS_TO_KEEP_AFTER_SUMMARY * 2

    if len(self.messages) <= messages_to_keep or self.token_count() < SUMMARY_TOKEN_THRESHOLD:
      return

    older_messages = self.messages[:-messages_to_keep]
    recent_messages = self.messages[-messages_to_keep:]
    summary = self.summarizer.summarize(older_messages)

    self.messages = [
      {"role": "user", "content": f"Summary of the earlier conversation:\n{summary}"},
      *recent_messages,
    ]
