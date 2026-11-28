"""A scripted stand-in for the LLM, so the agent can be tested with no network."""

from interior_agent.llm import ModelTurn, ToolCall


def say(text):
    """A final answer."""
    return ModelTurn(text, [])


def call(name, **args):
    """A turn that asks for one tool."""
    return ModelTurn("", [ToolCall(name, args, id=f"id-{name}")])


def calls(*pairs):
    """A turn that asks for several tools at once: calls(("place_item", {...}), ...)."""
    return ModelTurn("", [ToolCall(n, a, id=f"id-{i}") for i, (n, a) in enumerate(pairs)])


class ScriptedLLM:
    """Plays the script one turn per model call. An Exception in the script is raised."""

    def __init__(self, script, json_replies=(), repeat_last=False):
        self.script = list(script)
        self.json_replies = list(json_replies)
        self.repeat_last = repeat_last
        self.received = []          # everything the agent sent to the "model"
        self.json_requests = []
        self.calls_made = 0
        self.system = None
        self.tools = None

    def new_chat(self, system, tools):
        self.system, self.tools = system, tools
        return _Chat(self)

    def parse_json(self, system, text, schema):
        self.json_requests.append(text)
        reply = self.json_replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class _Chat:
    def __init__(self, llm):
        self.llm = llm

    def send(self, message):
        llm = self.llm
        llm.received.append(message)
        if llm.calls_made >= len(llm.script) and not llm.repeat_last:
            raise AssertionError("The script ran out: the agent called the model more often than planned.")
        entry = llm.script[min(llm.calls_made, len(llm.script) - 1)]
        llm.calls_made += 1
        if isinstance(entry, Exception):
            raise entry
        return entry
