"""LLM calls that current models need: reasoning room, temperature 0, files, history."""

from types import SimpleNamespace

import pytest
from onellm.errors import InvalidRequestError

from muxi.runtime.datatypes.observability import RequestContext
from muxi.runtime.formation.agents.agent import Agent
from muxi.runtime.services.llm import llm as llm_module
from muxi.runtime.services.llm.llm import LLM
from muxi.runtime.services.observability.context import (
    get_current_request_context,
    set_request_context,
)

ROOM = llm_module._REASONING_TOKEN_ROOM


def reply(content, finish_reason="stop", reasoning_tokens=0):
    choice = SimpleNamespace(message={"content": content}, finish_reason=finish_reason)
    usage = {"completion_tokens_details": {"reasoning_tokens": reasoning_tokens}}
    return SimpleNamespace(choices=[choice], usage=usage)


@pytest.fixture
def provider(monkeypatch):
    """Answer with the queued replies and record each request."""
    fake = SimpleNamespace(replies=[], requests=[])

    async def acreate(**params):
        fake.requests.append(params)
        answer = fake.replies.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(llm_module, "ChatCompletion", SimpleNamespace(acreate=acreate))
    monkeypatch.setattr(llm_module, "_models_that_reason", set())
    return fake


async def ask(max_tokens=50, **kwargs):
    llm = LLM(model="openai/test-model", max_retries=0, enable_circuit_breaker=False)
    messages = [{"role": "user", "content": "Hi"}]
    return await llm.chat(messages, max_tokens=max_tokens, caching=False, **kwargs)


def limits(provider):
    return [request.get("max_tokens") for request in provider.requests]


@pytest.mark.parametrize(
    "starved",
    [
        reply("", "length"),
        reply('{"agent": "tr', "length", reasoning_tokens=40),
        InvalidRequestError("max_tokens or model output limit was reached."),
    ],
)
async def test_retries_with_room_when_reasoning_used_the_limit(provider, starved):
    provider.replies = [starved, reply("travel"), reply("cook")]
    assert await ask() == "travel"
    assert await ask() == "cook"
    assert limits(provider) == [50, 50 + ROOM, 50 + ROOM]


async def test_tokens_of_both_calls_are_counted(provider):
    first, second = reply("", "length"), reply("travel")
    first.usage.update(prompt_tokens=10, completion_tokens=50, total_tokens=60)
    second.usage.update(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    provider.replies = [first, second]
    context = RequestContext(id="request", formation_id="formation")
    previous = get_current_request_context()
    set_request_context(context)
    try:
        await ask()
    finally:
        set_request_context(previous)
    assert context.tokens.total[0] == 75


async def test_a_long_answer_is_still_cut(provider):
    provider.replies = [reply("Once upon a", "length")]
    assert await ask() == "Once upon a"
    assert limits(provider) == [50]


async def test_no_limit_stays_no_limit(provider):
    provider.replies = [reply("Hello", reasoning_tokens=10)]
    await ask(max_tokens=None)
    assert limits(provider) == [None]


async def test_other_errors_are_not_retried(provider):
    provider.replies = [InvalidRequestError("Unknown parameter")]
    with pytest.raises(llm_module.LLMError):
        await ask()
    assert len(provider.requests) == 1


async def test_temperature_zero_is_sent(provider):
    provider.replies = [reply("a"), reply("b")]
    await ask(temperature=0)
    await ask()
    assert [request["temperature"] for request in provider.requests] == [0, 0.7]


async def test_files_become_content_of_the_last_user_message(tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("remember the milk")
    messages = [{"role": "user", "content": "Read it"}, {"role": "assistant", "content": "Ok"}]
    params = await LLM(model="openai/test-model")._prepare_chat_request(messages, [str(path)])

    assert "files" not in params
    assert params["messages"][0]["content"] == [
        {"type": "text", "text": "Read it"},
        {"type": "text", "text": "[File: note.txt]\nremember the milk"},
    ]
    assert params["messages"][1] == messages[1]
    assert messages[0]["content"] == "Read it"


def test_tool_calls_keep_the_gemini_signature():
    signature = {"google": {"thought_signature": "abc"}}
    call = {"id": "1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    assert Agent._tool_call_for_history({**call, "index": 0}) == call
    assert Agent._tool_call_for_history({**call, "extra_content": signature}) == {
        **call,
        "extra_content": signature,
    }
    as_object = SimpleNamespace(id="1", function=SimpleNamespace(name="f", arguments="{}"))
    assert Agent._tool_call_for_history(as_object) == call
