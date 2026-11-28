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
    llm = GeminiLLM(api_key="not-a-real-key", model="gemini-3.5-flash-lite", thinking="medium")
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
