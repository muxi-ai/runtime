"""One agent serves many users. Nothing of one user's turn may reach another's prompt."""

import asyncio
from collections import OrderedDict
from typing import Any, Dict, List

import pytest

from muxi.runtime.formation.agents.agent import Agent, _current_turn
from muxi.runtime.formation.agents.skill_dispatch import handle_activate_skill
from muxi.runtime.formation.skills.skill_manager import SkillManager


class _Overlord:
    """The little that an agent asks of its overlord here."""

    def __init__(self) -> None:
        self.skill_manager = None


def _agent(seen: Dict[str, List[Dict[str, Any]]]) -> Agent:
    """An agent whose turn only builds its messages, then waits like a model call does."""

    class Recorder(Agent):
        async def _process_message(self, message, user_id=None, clean_chat_context=None, **kwargs):
            self._current_session_id = kwargs.get("session_id") or "default"
            self._messages = self._assemble_messages_from_clean_context(
                clean_chat_context, self._messages[0]["content"]
            )
            await asyncio.sleep(0.01)
            self._messages.append({"role": "assistant", "content": f"answer for {user_id}"})
            await asyncio.sleep(0.01)
            seen[user_id] = self._messages
            return self._messages[-1]["content"]

    agent = Recorder.__new__(Recorder)
    agent.agent_id = "helper"
    agent.overlord = _Overlord()
    agent._session_skills = OrderedDict()
    agent._session_skills_max = 1_000
    agent._messages = [{"role": "system", "content": "You are helpful."}]
    return agent


def _context(user: str) -> Dict[str, Any]:
    return {
        "current_user_message": f"question of {user}",
        "long_term_memories": f"memory of {user}",
        "file_results": f"file of {user}",
        "buffer_turns": [{"role": "user", "content": f"history of {user}"}],
    }


def _ask(agent: Agent, user: str) -> Any:
    return agent.process_message(
        "x", user_id=user, session_id=user, clean_chat_context=_context(user)
    )


async def test_next_user_does_not_inherit_the_previous_users_prompt() -> None:
    seen: Dict[str, List[Dict[str, Any]]] = {}
    agent = _agent(seen)

    await _ask(agent, "alice")
    await _ask(agent, "bob")

    assert "memory of bob" in seen["bob"][0]["content"]
    assert "alice" not in str(seen["bob"])


async def test_users_at_the_same_time_keep_their_own_messages() -> None:
    seen: Dict[str, List[Dict[str, Any]]] = {}
    agent = _agent(seen)
    users = ["alice", "bob", "carol", "dave"]

    answers = await asyncio.gather(*[_ask(agent, user) for user in users])

    assert answers == [f"answer for {user}" for user in users]
    for user in users:
        others = [other for other in users if other != user]
        assert not any(other in str(seen[user]) for other in others)


async def test_a_turn_leaves_the_agent_as_it_was() -> None:
    agent = _agent({})

    await _ask(agent, "alice")

    assert agent._messages == [{"role": "system", "content": "You are helpful."}]
    assert _current_turn.get() is None


async def test_a_failed_turn_is_cleaned_up() -> None:
    agent = _agent({})

    with pytest.raises(AttributeError):
        await agent.process_message("x", user_id="alice", clean_chat_context=None)

    assert _current_turn.get() is None


async def test_activated_skill_is_kept_for_its_session_only() -> None:
    agent = _agent({})

    async def activate(agent_id, parameters, overlord, messages, session_id):
        messages[0]["content"] += "\n\nHow to make a PDF"
        return {"status": "activated"}

    agent._current_session_id = "one"
    result = await agent._activate_skill(activate, {"skill_name": "pdf"})

    assert result == {"status": "activated"}
    assert agent._session_skills == {"one": "\n\nHow to make a PDF"}


async def test_active_skill_is_loaded_again_when_its_instructions_are_missing(tmp_path) -> None:
    folder = tmp_path / "pdf"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: pdf\ndescription: Make a PDF\n---\nHow to make a PDF"
    )
    overlord = _Overlord()
    overlord.skill_manager = SkillManager(skills_dir=tmp_path)
    overlord.skill_manager.load_public_skills(["pdf"])

    async def activate(agent_id: str, messages: List[Dict[str, Any]]) -> str:
        result = await handle_activate_skill(
            agent_id, {"skill_name": "pdf"}, overlord, messages, "session"
        )
        return result["status"]

    first = [{"role": "system", "content": "You are helpful."}]
    assert await activate("one", first) == "activated"
    assert await activate("one", first) == "already_active"
    assert first[0]["content"].count("How to make a PDF") == 1

    other_agent = [{"role": "system", "content": "You are also helpful."}]
    assert await activate("two", other_agent) == "activated"
    assert "How to make a PDF" in other_agent[0]["content"]


def test_planner_knows_the_conversation_and_the_files() -> None:
    agent = _agent({})
    agent._messages = agent._assemble_messages_from_clean_context(
        _context("alice"), "You are helpful."
    )

    background = agent._planning_background()

    assert "User: history of alice" in background
    assert "=== FILE PROCESSING RESULTS ===\nfile of alice" in background
    assert "question of alice" not in background


def test_planner_background_is_empty_without_history() -> None:
    assert _agent({})._planning_background() == ""
