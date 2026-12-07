import json
import logging
from urllib.parse import urlsplit

from starlette.datastructures import Headers

logger = logging.getLogger("server.probes")


def _url_without_secrets(value):
  if not value:
    return None
  try:
    parts = urlsplit(value[:2048])
    return parts._replace(
      netloc=parts.netloc.rsplit("@", 1)[-1], query="", fragment="",
    ).geturl()
  except ValueError:
    return "<invalid URL>"


class ProbeRequestLoggingMiddleware:
  """Opt-in diagnostics for local model discovery, without buffering responses."""

  def __init__(self, app, enabled=False):
    self.app = app
    self.enabled = enabled

  async def __call__(self, scope, receive, send):
    if (
      not self.enabled
      or scope["type"] != "http"
      or scope["path"] not in {"/health", "/v1/models"}
    ):
      await self.app(scope, receive, send)
      return

    headers = Headers(scope=scope)

    async def log_response_start(message):
      if message["type"] == "http.response.start":
        logger.info("probe_request %s", json.dumps({
          "method": scope["method"],
          "path": scope["path"],
          "status": message["status"],
          "client": scope.get("client"),
          "origin": _url_without_secrets(headers.get("origin")),
          "referer": _url_without_secrets(headers.get("referer")),
          "user_agent": headers.get("user-agent", "")[:512],
        }, ensure_ascii=True))
      await send(message)

    await self.app(scope, receive, log_response_start)
