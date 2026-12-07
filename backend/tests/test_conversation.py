from assistant.conversation import SUMMARY_TOKEN_THRESHOLD, ConversationHistory

# About 3,000 tokens: four of these put a history over the summary threshold.
LONG_TEXT = "incident " * 3_000


class FakeSummarizer:
  def __init__(self, error=None):
    self.error = error
    self.calls = []

  def summarize(self, messages):
    self.calls.append(messages)
    if self.error:
      raise self.error
    return "the summary"


def test_record_turn_stores_the_plain_question_and_answer():
  history = ConversationHistory(FakeSummarizer())
  history.record_turn("What happened?", "An incident.")

  assert history.as_messages() == [
    {"role": "user", "content": "What happened?"},
    {"role": "assistant", "content": "An incident."},
  ]
  assert history.user_questions() == ["What happened?"]


def test_long_history_is_summarized_keeping_the_last_two_turns():
  summarizer = FakeSummarizer()
  history = ConversationHistory(summarizer)
  history.record_turn("q1", LONG_TEXT)
  history.record_turn("q2", LONG_TEXT)
  history.record_turn("q3", LONG_TEXT)
  assert summarizer.calls == []  # still under the threshold

  history.record_turn("q4", LONG_TEXT)

  messages = history.as_messages()
  assert len(summarizer.calls) == 1
  assert messages[0] == {"role": "user", "content": "Summary of the earlier conversation:\nthe summary"}
  assert [m["content"] for m in messages[1:] if m["role"] == "user"] == ["q3", "q4"]
  # Only the turns that were dropped went to the summarizer.
  assert [m["content"] for m in summarizer.calls[0] if m["role"] == "user"] == ["q1", "q2"]


def test_short_history_is_left_alone():
  summarizer = FakeSummarizer()
  history = ConversationHistory(summarizer)
  history.record_turn("q1", LONG_TEXT * 2)
  history.record_turn("q2", LONG_TEXT * 2)

  # Over the token threshold, but only two turns: nothing older to compress.
  assert history.token_count() >= SUMMARY_TOKEN_THRESHOLD
  assert summarizer.calls == []
  assert len(history.as_messages()) == 4


def test_failed_summary_keeps_the_history_and_does_not_raise():
  history = ConversationHistory(FakeSummarizer(error=RuntimeError("OpenAI is down")))
  for i in range(4):
    history.record_turn(f"q{i}", LONG_TEXT)

  assert history.user_questions() == ["q0", "q1", "q2", "q3"]
