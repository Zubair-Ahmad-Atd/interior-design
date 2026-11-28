"""Tests for the Gemini adapter with a stand-in client: no network, no key."""

import pytest
from google.genai import errors, types

from interior_agent import llm as llm_module
from interior_agent.llm import GeminiLLM, LLMError, ToolCall, ToolResult, ToolSpec


class StubModels:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def generate_content(self, model, contents, config):
        self.requests.append({"model": model, "contents": list(contents), "config": config})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class StubClient:
    def __init__(self, responses):
        self.models = StubModels(responses)


def reply(*parts):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


def make(responses):
    llm = GeminiLLM(api_key="not-a-real-key", model="gemini-3.5-flash-lite", thinking="medium", rpm=0)
    llm.client = StubClient(responses)
    return llm


TOOLS = [
    ToolSpec("check_layout", "Run the checker."),
    ToolSpec("place_item", "Place an item.", {"type": "object", "properties": {"x": {"type": "number"}},
                                              "required": ["x"]}),
]


def test_tools_become_function_declarations_and_automatic_calling_is_off():
    llm = make([reply(types.Part(text="hi"))])
    chat = llm.new_chat("system text", TOOLS)
    chat.send("hello")
    request = llm.client.models.requests[0]
    assert request["model"] == "gemini-3.5-flash-lite"
    config = request["config"]
    assert config.system_instruction == "system text"
    names = [d.name for d in config.tools[0].function_declarations]
    assert names == ["check_layout", "place_item"]
    assert config.tools[0].function_declarations[1].parameters_json_schema["required"] == ["x"]
    assert config.automatic_function_calling.disable is True


def test_function_calls_are_read_and_the_model_turn_is_kept_untouched():
    call_part = types.Part(function_call=types.FunctionCall(name="check_layout", args={}, id="c1"),
                           thought_signature=b"signature-bytes")
    first = reply(call_part)
    llm = make([first, reply(types.Part(text="All good."))])
    chat = llm.new_chat("s", TOOLS)

    turn = chat.send("start")
    assert turn.calls == [ToolCall("check_layout", {}, "c1")] and turn.text == ""

    final = chat.send([ToolResult(turn.calls[0], '{"passed": true}')])
    assert final.text == "All good." and final.calls == []

    second_request = llm.client.models.requests[1]["contents"]
    assert second_request[1] is first.candidates[0].content            # the very same object
    assert second_request[1].parts[0].thought_signature == b"signature-bytes"
    answer = second_request[2]
    assert answer.role == "user"
    response = answer.parts[0].function_response
    assert (response.name, response.id) == ("check_layout", "c1")
    assert response.response == {"result": '{"passed": true}'}


def test_several_calls_in_one_turn_get_several_answers_in_one_message():
    first = reply(
        types.Part(function_call=types.FunctionCall(name="place_item", args={"x": 1.0}, id="a")),
        types.Part(function_call=types.FunctionCall(name="check_layout", args={}, id="b")))
    llm = make([first, reply(types.Part(text="ok"))])
    chat = llm.new_chat("s", TOOLS)
    turn = chat.send("go")
    assert [c.id for c in turn.calls] == ["a", "b"] and turn.calls[0].args == {"x": 1.0}
    chat.send([ToolResult(c, "{}") for c in turn.calls])
    parts = llm.client.models.requests[1]["contents"][2].parts
    assert [p.function_response.id for p in parts] == ["a", "b"]


def test_thinking_text_is_not_part_of_the_answer():
    llm = make([reply(types.Part(text="let me think", thought=True), types.Part(text="The answer."))])
    assert llm.new_chat("s", TOOLS).send("q").text == "The answer."


def test_an_empty_answer_raises_a_clear_error():
    llm = make([types.GenerateContentResponse(candidates=[])])
    with pytest.raises(LLMError, match="empty answer"):
        llm.new_chat("s", TOOLS).send("q")


def test_busy_service_is_retried(monkeypatch):
    monkeypatch.setattr(llm_module.time, "sleep", lambda seconds: None)
    busy = errors.APIError(503, {"error": {"message": "overloaded"}})
    llm = make([busy, busy, reply(types.Part(text="fine"))])
    assert llm.new_chat("s", TOOLS).send("q").text == "fine"
    assert len(llm.client.models.requests) == 3


def test_a_real_error_is_not_retried(monkeypatch):
    monkeypatch.setattr(llm_module.time, "sleep", lambda seconds: None)
    llm = make([errors.APIError(400, {"error": {"message": "bad request"}})])
    with pytest.raises(LLMError, match="code 400"):
        llm.new_chat("s", TOOLS).send("q")
    assert len(llm.client.models.requests) == 1


def test_giving_up_after_the_last_attempt(monkeypatch):
    monkeypatch.setattr(llm_module.time, "sleep", lambda seconds: None)
    busy = errors.APIError(429, {"error": {"message": "rate limit"}})
    llm = make([busy] * llm_module.MAX_ATTEMPTS)
    with pytest.raises(LLMError, match="code 429"):
        llm.new_chat("s", TOOLS).send("q")


def test_parse_json_asks_for_json_and_returns_the_text():
    llm = make([reply(types.Part(text='{"staff": 3}'))])
    text = llm.parse_json("sys", "3 staff", {"type": "object"})
    assert text == '{"staff": 3}'
    config = llm.client.models.requests[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == {"type": "object"}


def test_settings_read_the_key_and_model_from_the_environment(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    monkeypatch.setenv("GEMINI_MODEL", "my-model")
    assert llm_module.load_settings() == ("abc", "my-model")
    monkeypatch.delenv("GEMINI_MODEL")
    assert llm_module.load_settings() == ("abc", llm_module.DEFAULT_MODEL)


def test_a_missing_key_gives_a_helpful_error(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        llm_module.load_settings()


class FakeConnectError(Exception):
    """Stands in for httpx's ConnectError (its module name starts with httpx)."""
FakeConnectError.__module__ = "httpx2"


def test_a_connection_failure_is_retried_then_explained(monkeypatch):
    monkeypatch.setattr(llm_module.time, "sleep", lambda seconds: None)
    llm = make([FakeConnectError("[WinError 10065] unreachable host")] * llm_module.MAX_ATTEMPTS)
    with pytest.raises(LLMError, match="Cannot reach the Gemini service"):
        llm.new_chat("s", TOOLS).send("q")
    assert len(llm.client.models.requests) == llm_module.MAX_ATTEMPTS


def test_a_short_connection_drop_is_survived(monkeypatch):
    monkeypatch.setattr(llm_module.time, "sleep", lambda seconds: None)
    llm = make([ConnectionResetError("reset"), reply(types.Part(text="fine"))])
    assert llm.new_chat("s", TOOLS).send("q").text == "fine"


def test_a_programming_error_is_not_disguised_as_a_network_problem():
    llm = make([ZeroDivisionError("bug")])
    with pytest.raises(ZeroDivisionError):
        llm.new_chat("s", TOOLS).send("q")


def test_the_agent_chat_asks_for_the_chosen_thinking_level():
    llm = make([reply(types.Part(text="hi"))])
    llm.thinking = "high"
    llm.new_chat("s", TOOLS).send("q")
    config = llm.client.models.requests[0]["config"]
    assert config.thinking_config.thinking_level == types.ThinkingLevel.HIGH


def test_the_parser_call_does_not_pay_for_deep_thinking():
    llm = make([reply(types.Part(text="{}"))])
    llm.parse_json("sys", "text", {"type": "object"})
    assert llm.client.models.requests[0]["config"].thinking_config is None


def test_thinking_level_comes_from_the_environment(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("GEMINI_THINKING", raising=False)
    assert llm_module.load_thinking_level() == "medium"            # the default
    monkeypatch.setenv("GEMINI_THINKING", " HIGH ")
    assert llm_module.load_thinking_level() == "high"
    monkeypatch.setenv("GEMINI_THINKING", "extreme")
    with pytest.raises(LLMError, match="GEMINI_THINKING"):
        llm_module.load_thinking_level()


# ---------- rate limits: pace our calls and obey "retry in N s" ----------

def quota_error(text, code=429):
    return errors.APIError(code, {"error": {"message": text, "status": "RESOURCE_EXHAUSTED"}})


def test_a_per_minute_limit_waits_as_long_as_gemini_asks_then_succeeds(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", sleeps.append)
    limit = quota_error("Quota exceeded ... PerMinutePerProjectPerModel-FreeTier. Please retry in 29.598412713s.")
    llm = make([limit, reply(types.Part(text="fine"))])
    assert llm.new_chat("s", TOOLS).send("q").text == "fine"
    assert sleeps == [pytest.approx(30.598, abs=0.01)]                       # asked 29.6 s, we wait that plus a second


def test_the_wait_is_capped(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", sleeps.append)
    llm = make([quota_error("Please retry in 600s."), reply(types.Part(text="ok"))])
    llm.new_chat("s", TOOLS).send("q")
    assert sleeps == [llm_module.MAX_WAIT_S]


def test_a_daily_limit_is_not_retried_and_is_explained(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", sleeps.append)
    llm = make([quota_error("Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier. Please retry in 40000s.")])
    with pytest.raises(LLMError) as caught:
        llm.new_chat("s", TOOLS).send("q")
    assert sleeps == [] and len(llm.client.models.requests) == 1
    message = str(caught.value)
    assert "code 429" in message and "daily" in message and "Pacific" in message and len(message) < 400


def test_a_minute_limit_that_keeps_failing_ends_with_a_short_sentence(monkeypatch):
    monkeypatch.setattr(llm_module.time, "sleep", lambda seconds: None)
    llm = make([quota_error("PerMinute ... Please retry in 5s.")] * llm_module.MAX_ATTEMPTS)
    with pytest.raises(LLMError) as caught:
        llm.new_chat("s", TOOLS).send("q")
    message = str(caught.value)
    assert "too many requests per minute" in message and "GEMINI_RPM" in message and len(message) < 300


def test_calls_are_spaced_to_stay_under_the_per_minute_budget(monkeypatch):
    clock = {"now": 100.0}
    slept = []
    monkeypatch.setattr(llm_module.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: (slept.append(s), clock.__setitem__("now", clock["now"] + s)))
    llm = make([reply(types.Part(text="a")), reply(types.Part(text="b")), reply(types.Part(text="c"))])
    llm.rpm = 12                                                              # one call every 5 seconds
    chat = llm.new_chat("s", TOOLS)
    for _ in range(3):
        chat.send("q")
    assert len(slept) == 2 and all(s == pytest.approx(5.0) for s in slept)    # nothing before the first call


def test_no_waiting_when_the_budget_is_off(monkeypatch):
    slept = []
    monkeypatch.setattr(llm_module.time, "sleep", slept.append)
    llm = make([reply(types.Part(text="a")), reply(types.Part(text="b"))])
    chat = llm.new_chat("s", TOOLS)
    chat.send("q"); chat.send("q")
    assert slept == []


def test_rpm_setting_from_the_environment(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.delenv("GEMINI_RPM", raising=False)
    assert llm_module.load_rpm() == llm_module.DEFAULT_RPM
    monkeypatch.setenv("GEMINI_RPM", "0")
    assert llm_module.load_rpm() == 0
    for bad in ("fast", "-3"):
        monkeypatch.setenv("GEMINI_RPM", bad)
        with pytest.raises(LLMError, match="GEMINI_RPM"):
            llm_module.load_rpm()


def test_a_users_key_works_even_when_the_project_has_no_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.find_dotenv", lambda **kw: "")
    llm = GeminiLLM(api_key="user-key-123456", thinking="medium", rpm=0)
    assert llm.model == llm_module.default_model()


def test_key_and_model_errors_get_plain_sentences():
    key_error = errors.ClientError(400, {"error": {"message": "API key not valid. Please pass a valid API key."}})
    assert "did not accept the API key" in llm_module._describe_api_error(key_error, "m")
    missing = errors.ClientError(404, {"error": {"message": "models/zzz is not found"}})
    assert 'does not know a model called "zzz"' in llm_module._describe_api_error(missing, "zzz")
