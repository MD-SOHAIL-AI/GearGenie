"""Gemini calls with retry and model fallback."""
import logging
import time

from pydantic import BaseModel

from .config import get_settings

log = logging.getLogger("geargenie.llm")
TIMEOUT_MS = 20_000
COOLDOWN_S = 120  # how long a busy or missing model is skipped


class LLMError(Exception):
    """A message safe to show to the user."""


class Gemini:
    def __init__(self):
        from google import genai
        from google.genai import types
        s = get_settings()
        if not s.has_gemini:
            raise LLMError("No Gemini API key. Add GEMINI_API_KEY to the .env file and restart.")
        self.key = s.gemini_api_key.strip()
        self.types = types
        self.client = genai.Client(api_key=self.key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))
        self.models = [m.strip() for m in s.gemini_models.split(",") if m.strip()]
        self.last_model = ""
        self.resting: dict[str, float] = {}

    def image_part(self, data: bytes, mime_type: str):
        return self.types.Part.from_bytes(data=data, mime_type=mime_type)

    def generate(self, system: str, contents, schema: type[BaseModel]) -> BaseModel:
        config = self.types.GenerateContentConfig(
            system_instruction=system, temperature=0.1,
            response_mime_type="application/json", response_schema=schema)
        reason = "the service did not answer"
        for attempt in range(2):
            # If every model is resting, try them all rather than fail without asking.
            ready = [m for m in self.models if self.resting.get(m, 0) <= time.monotonic()] or self.models
            for model in ready:
                started = time.monotonic()
                try:
                    response = self.client.models.generate_content(model=model, contents=contents, config=config)
                    self.last_model = model
                    log.info("Gemini %s answered in %.1fs", model, time.monotonic() - started)
                    if isinstance(response.parsed, schema):
                        return response.parsed
                    return schema.model_validate_json(response.text or "")
                except Exception as error:  # SDK raises several unrelated types
                    code = getattr(error, "code", None)
                    log.warning("Gemini %s failed: %s", model, str(error).replace(self.key, "***")[:300])
                    if code in (400, 401, 403) and "API key" in str(error):
                        raise LLMError("Gemini rejected the API key. Check GEMINI_API_KEY in .env.") from None
                    self.resting[model] = time.monotonic() + COOLDOWN_S
                    reason = {429: "the free quota or rate limit was reached", 503: "the model is overloaded"}.get(
                        code, "the request failed")
            time.sleep(3 * (attempt + 1))
        raise LLMError(f"Gemini is unavailable: {reason}. Try again in a minute.")


_llm = None


def get_llm():
    global _llm
    if _llm is None:
        _llm = Gemini()
    return _llm


class Unavailable:
    """Stands in for Gemini when it cannot be created, so answers fall back to manual passages."""

    def __init__(self, reason: str):
        self.reason = reason

    def generate(self, *_args):
        raise LLMError(self.reason)


def get_llm_or_reason():
    try:
        return get_llm()
    except LLMError as error:
        return Unavailable(str(error))
