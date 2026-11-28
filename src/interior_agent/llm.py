"""A small layer between the agent and the LLM provider (Phase 5).

The agent only knows ToolSpec, ToolCall, ToolResult and ModelTurn. Everything that
is specific to Gemini lives in GeminiLLM, so the agent can be tested without any
network and the provider can be swapped later.
"""

import os
import re
import time
from dataclasses import dataclass
from typing import Protocol

DEFAULT_MODEL = "gemini-3.5-flash-lite"
RETRY_CODES = {429, 500, 503, 504}     # busy or rate-limited: worth trying again
MAX_ATTEMPTS = 4
MAX_WAIT_S = 90                        # never wait longer than this for one retry
DEFAULT_RPM = 12                       # the free tier allows 15 requests a minute per model; stay under it


class LLMError(Exception):
    """The model could not be reached or gave nothing usable."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict | None = None      # JSON schema; None means no arguments


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass(frozen=True)
class ToolResult:
    call: ToolCall
    content: str


@dataclass
class ModelTurn:
    text: str                  # what the model wrote ("" if it only called tools)
    calls: list[ToolCall]      # tools it wants run


class Chat(Protocol):
    def send(self, message: "str | list[ToolResult]") -> ModelTurn:
        """Send user text or tool results; return the model's next turn."""


class LLM(Protocol):
    def new_chat(self, system: str, tools: list[ToolSpec]) -> Chat: ...

    def parse_json(self, system: str, text: str, schema: dict) -> str:
        """One call that must answer with JSON matching `schema`."""


# ---------- settings ----------

def load_settings() -> tuple[str, str]:
    """Read the API key and model name from the environment or the .env file."""
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        raise LLMError("No API key found. Add GEMINI_API_KEY=your-key to the .env file "
                       "in the project folder.")
    return key, os.getenv("GEMINI_MODEL") or DEFAULT_MODEL


def default_model() -> str:
    """The project's model name (GEMINI_MODEL in .env), without needing a key."""
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    return os.getenv("GEMINI_MODEL") or DEFAULT_MODEL


def has_default_key() -> bool:
    """True when the project has its own key in the environment or the .env file."""
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


# ---------- Gemini ----------

def _is_network_error(error: Exception) -> bool:
    """True for 'could not connect / timed out' errors, whatever HTTP library raised them."""
    if isinstance(error, (OSError, TimeoutError)):
        return True
    module = type(error).__module__ or ""
    return module.startswith(("httpx", "httpcore"))


THINKING_LEVELS = ("minimal", "low", "medium", "high")
DEFAULT_THINKING = "medium"


def load_thinking_level() -> str:
    """How hard the agent model thinks before each step (GEMINI_THINKING in .env).

    Google's guidance for Flash-Lite agents that call tools is to use "medium" or "high";
    its own default, "minimal", makes the model act without planning.
    """
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    level = (os.getenv("GEMINI_THINKING") or DEFAULT_THINKING).strip().lower()
    if level not in THINKING_LEVELS:
        raise LLMError(f'GEMINI_THINKING must be one of {", ".join(THINKING_LEVELS)} (got "{level}").')
    return level


def load_rpm() -> int:
    """Most model calls per minute we allow ourselves (GEMINI_RPM in .env; 0 = no limit).

    The free tier allows 15 calls a minute per model, and one agent run makes many calls
    in quick succession, so by default we pace them. Paid accounts can set GEMINI_RPM=0.
    """
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    raw = (os.getenv("GEMINI_RPM") or str(DEFAULT_RPM)).strip()
    try:
        rpm = int(raw)
    except ValueError:
        raise LLMError(f'GEMINI_RPM must be a whole number (got "{raw}"). Use 0 for no limit.')
    if rpm < 0:
        raise LLMError("GEMINI_RPM cannot be negative. Use 0 for no limit.")
    return rpm


def _retry_wait_seconds(error) -> float | None:
    """How long Gemini says to wait ("Please retry in 29.5s" or retryDelay '29s'), if it says."""
    text = str(error)
    match = re.search(r"retry in ([0-9.]+)\s*s", text, re.I) or re.search(r"retryDelay'?\"?:\s*'?\"?([0-9.]+)s", text)
    return float(match.group(1)) if match else None


def _describe_api_error(error, model: str) -> str:
    """A short plain sentence for the errors people actually hit."""
    text = str(error)
    if error.code == 429:
        if "PerDay" in text:
            return (f"The daily Gemini quota for {model} is used up. It resets at midnight Pacific time "
                    "(about 13:00 in Pakistan). You can also try another model or enable billing.")
        return (f"Gemini says there were too many requests per minute for {model}. "
                "Wait a minute and try again, or lower GEMINI_RPM in .env.")
    lower = text.lower()
    if error.code in (400, 401, 403) and ("api key" in lower or "api_key" in lower
                                           or "permission_denied" in lower or error.code == 401):
        return ("Gemini did not accept the API key. Check that it was copied completely, "
                "that it is a Gemini key from Google AI Studio, and that it is still enabled.")
    if error.code == 404:
        return (f'Gemini does not know a model called "{model}". '
                "Check the spelling, for example gemini-3.5-flash-lite.")
    first_line = text.strip().splitlines()[0] if text.strip() else "no details"
    return first_line[:300]


class GeminiLLM:
    def __init__(self, api_key: str | None = None, model: str | None = None,
                 thinking: str | None = None, rpm: int | None = None):
        from google import genai

        if api_key is None:
            api_key, env_model = load_settings()          # the project's own key
            model = model or env_model
        elif model is None:
            model = default_model()                       # a user's key with the project's model
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.thinking = thinking if thinking is not None else load_thinking_level()
        self.rpm = rpm if rpm is not None else load_rpm()
        self._last_call = None                      # when the previous call started (monotonic seconds)

    def _pace(self) -> None:
        """Wait, if needed, so we stay under our calls-per-minute budget."""
        if not self.rpm:
            return
        gap = 60.0 / self.rpm
        if self._last_call is not None:
            wait = gap - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
        self._last_call = time.monotonic()

    def new_chat(self, system: str, tools: list[ToolSpec]) -> "GeminiChat":
        return GeminiChat(self, system, tools)

    def parse_json(self, system: str, text: str, schema: dict) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
        )
        response = self._generate(text, config)
        return response.text or ""

    def _generate(self, contents, config):
        """Call the model, trying again a few times when the service is busy."""
        from google.genai import errors

        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._pace()
            try:
                return self.client.models.generate_content(
                    model=self.model, contents=contents, config=config)
            except errors.APIError as error:
                daily = error.code == 429 and "PerDay" in str(error)       # waiting a minute will not help
                if error.code in RETRY_CODES and attempt < MAX_ATTEMPTS and not daily:
                    hint = _retry_wait_seconds(error)
                    time.sleep(min(MAX_WAIT_S, hint + 1) if hint is not None else 2 ** attempt)
                    continue
                raise LLMError(f"The model call failed (code {error.code}): "
                               f"{_describe_api_error(error, self.model)}") from error
            except Exception as error:
                if not _is_network_error(error):
                    raise                                   # a real bug: do not hide it
                if attempt < MAX_ATTEMPTS:
                    time.sleep(2 ** attempt)
                    continue
                raise LLMError("Cannot reach the Gemini service. Check your internet connection "
                               f"(VPN or proxy too) and try again. Details: {error}") from error
        raise LLMError("The model call failed.")        # not reached


class GeminiChat:
    """One conversation. It keeps the full history, exactly as Gemini sent it."""

    def __init__(self, llm: GeminiLLM, system: str, tools: list[ToolSpec]):
        from google.genai import types

        declarations = []
        for tool in tools:
            extra = {"parameters_json_schema": tool.parameters} if tool.parameters else {}
            declarations.append(types.FunctionDeclaration(
                name=tool.name, description=tool.description, **extra))
        self.llm = llm
        self.config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            thinking_config=types.ThinkingConfig(thinking_level=llm.thinking.upper()),
        )
        self.contents: list = []

    def send(self, message: "str | list[ToolResult]") -> ModelTurn:
        from google.genai import types

        if isinstance(message, str):
            parts = [types.Part(text=message)]
        else:
            parts = [
                types.Part(function_response=types.FunctionResponse(
                    name=r.call.name, id=r.call.id, response={"result": r.content}))
                for r in message
            ]
        self.contents.append(types.Content(role="user", parts=parts))

        response = self.llm._generate(self.contents, self.config)
        candidate = response.candidates[0] if response.candidates else None
        content = candidate.content if candidate else None
        if content is None or not content.parts:
            reason = candidate.finish_reason if candidate else "no candidates"
            raise LLMError(f"The model returned an empty answer (finish reason: {reason}).")

        # Keep the model's turn untouched: Gemini 3 models need their thought
        # signatures sent back exactly where they were received.
        self.contents.append(content)

        text = "".join(p.text for p in content.parts if p.text and not p.thought)
        calls = [ToolCall(p.function_call.name, dict(p.function_call.args or {}), p.function_call.id)
                 for p in content.parts if p.function_call]
        return ModelTurn(text.strip(), calls)
