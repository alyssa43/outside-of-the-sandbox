import os
from dotenv import load_dotenv
from openai import OpenAI
from tracing import traces

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = "text-embedding-3-small"
# Well under the SDK's 10-minute default, so a stalled request can't hold up an answer.
TIMEOUT_SECONDS = 30.0

class Embedder:
  def __init__(self, client, model):
    self.client = client
    self.model = model

  def embed(self, texts):
    if self.client is None:
      raise RuntimeError("Set OPENAI_API_KEY to create embeddings.")
    with traces.model_call("Create search embedding", self.model):
      response = self.client.embeddings.create(model=self.model, input=texts)

    return [item.embedding for item in response.data]


embedder = Embedder(
  OpenAI(api_key=OPENAI_API_KEY, timeout=TIMEOUT_SECONDS, max_retries=1) if OPENAI_API_KEY else None,
  MODEL,
)
