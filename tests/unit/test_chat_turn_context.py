"""Uploaded files, services without credentials, and workflow plans reach the model intact."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from muxi.runtime.datatypes.workflow import SubTask, Workflow
from muxi.runtime.formation.overlord.clarification import UnifiedClarificationSystem
from muxi.runtime.formation.overlord.overlord import (
    Overlord,
    _file_results,
    _sections_to_preserve,
)
from muxi.runtime.formation.prompts.loader import PromptLoader
from muxi.runtime.formation.workflow.decomposer import TaskDecomposer
from muxi.runtime.formation.workflow.executor import WorkflowExecutor


@pytest.fixture(autouse=True)
def _prompts() -> None:
    PromptLoader.initialize()


ENHANCED = """=== CURRENT REQUEST ===
User: What color is this?

=== FILE PROCESSING RESULTS [req:1a2b] ===
[File Processing Result]: a red square

=== RELEVANT MEMORIES ===
Likes blue.

=== CONVERSATION CONTEXT (Most Recent First) ===
User: What color is this?"""


def test_clarification_keeps_files_and_memories() -> None:
    kept = _sections_to_preserve(ENHANCED)

    assert "a red square" in kept
    assert "Likes blue." in kept
    assert "CONVERSATION CONTEXT" not in kept


def test_clarification_keeps_memories_without_files() -> None:
    message = "=== CURRENT REQUEST ===\nUser: Hi\n\n=== RELEVANT MEMORIES ===\nLikes blue."

    assert _sections_to_preserve(message) == "=== RELEVANT MEMORIES ===\nLikes blue.\n\n"
    assert _sections_to_preserve("Hi") == ""


def test_file_results_are_only_the_files() -> None:
    assert _file_results(ENHANCED) == "[File Processing Result]: a red square"
    assert _file_results("Hi") == ""


def _task(task_id: str, *dependencies: str) -> SubTask:
    return SubTask(
        id=task_id,
        description=f"Do {task_id}",
        required_capabilities=["general"],
        dependencies=list(dependencies),
    )


def test_workflow_task_sees_the_uploaded_file() -> None:
    executor = WorkflowExecutor.__new__(WorkflowExecutor)

    prompt = executor._create_task_prompt(_task("task_1"), {"file_results": "a red square"})

    assert "a red square" in prompt


async def test_clarification_knows_that_a_service_needs_no_credentials() -> None:
    system = UnifiedClarificationSystem.__new__(UnifiedClarificationSystem)
    system.style = "conversational"
    system.llm = SimpleNamespace(
        chat=AsyncMock(return_value='{"needs_clarification": false, "mcp_service": "weather"}')
    )
    system.overlord = SimpleNamespace(
        formation_config={
            "mcp": {
                "servers": [
                    {"id": "weather", "description": "Weather"},
                    {"id": "github-mcp", "description": "GitHub"},
                ]
            }
        },
        _mcp_servers_with_user_credentials={"github-mcp": {"service": "github"}},
    )

    await system._analyze_request("What's the weather in Oslo?", {})

    prompt = system.llm.chat.call_args.args[0][0]["content"]
    assert "weather: ready (needs no credentials from the user)" in prompt
    assert "github-mcp: ready" not in prompt


JSON_PLAN = """{"analysis": "Two steps", "tasks": [
 {"task_id": "task_1", "description": "Get data", "required_capabilities": ["search, web"],
  "dependencies": [], "estimated_complexity": 2, "assigned_agent": "scout"},
 {"task_id": "task_2", "description": "Compare", "required_capabilities": [],
  "dependencies": ["task_1"], "estimated_complexity": 40, "assigned_agent": null}]}"""


@pytest.mark.parametrize("reply", [JSON_PLAN, f"Here it is:\n```json\n{JSON_PLAN}\n```"])
def test_json_plan_keeps_the_order_of_tasks(reply: str) -> None:
    workflow = TaskDecomposer()._parse_llm_decomposition("wrk_1", "x", reply)

    first, second = workflow.tasks["task_1"], workflow.tasks["task_2"]
    assert first.required_capabilities == ["search, web"]
    assert first.assigned_agent_id == "scout"
    assert second.dependencies == ["task_1"]
    assert second.required_capabilities == ["general"]
    assert second.assigned_agent_id is None
    assert second.estimated_complexity == 10


def test_text_plan_with_quoted_dependencies_keeps_the_order() -> None:
    reply = (
        "### TASKS\n"
        "**Task_ID:** task_1\n**Description:** Get data\n**Dependencies:** none\n\n"
        '**Task_ID:** task_2\n**Description:** Compare\n**Dependencies:** ["task_1"]\n'
    )

    workflow = TaskDecomposer()._parse_llm_decomposition("wrk_1", "x", reply)

    assert workflow.tasks["task_2"].dependencies == ["task_1"]


@pytest.mark.parametrize("provider, enforced", [("openai", True), ("anthropic", False)])
async def test_plan_is_asked_for_as_json(provider: str, enforced: bool) -> None:
    llm = SimpleNamespace(_provider=provider, chat=AsyncMock(return_value=JSON_PLAN))
    decomposer = TaskDecomposer(llm=llm)

    workflow = await decomposer._llm_decompose_request("wrk_1", "x")

    assert list(workflow.tasks) == ["task_1", "task_2"]
    assert ("response_format" in llm.chat.call_args.kwargs) is enforced


async def test_workflow_answer_is_written_for_the_user() -> None:
    overlord = Overlord.__new__(Overlord)
    overlord._apply_persona = AsyncMock(return_value="A readable report")
    report = "word " * 1_000
    workflow = Workflow(
        id="wrk_1",
        user_request="x",
        tasks={"task_1": _task("task_1"), "task_2": _task("task_2", "task_1")},
    )
    results = [
        {
            "task_id": task_id,
            "description": task_id,
            "status": "completed",
            "outputs": {"main": {"result": report}},
        }
        for task_id in workflow.tasks
    ]

    response = await overlord._synthesize_workflow_results(results, "Write a report", workflow)

    assert response.content == "A readable report"
    raw = overlord._apply_persona.call_args.args[0]
    notes, end_result = raw.split("### Task 2")
    assert "truncated" in notes
    assert "truncated" not in end_result


def _reports(workflow: Workflow, words: int) -> str:
    results = [
        {
            "task_id": task_id,
            "description": task_id,
            "status": "completed",
            "outputs": {"main": {"result": f"start of {task_id} " + "word " * words}},
        }
        for task_id in workflow.tasks
    ]
    return Overlord.__new__(Overlord)._consolidate_workflow_results(results, results, workflow)


def test_independent_reports_share_the_space() -> None:
    names = ["one", "two", "three"]
    workflow = Workflow(id="wrk_1", user_request="x", tasks={n: _task(n) for n in names})

    sections = _reports(workflow, 10_000).split("### Task ")[1:]

    assert len(sections) == 3
    for name, section in zip(names, sections):
        assert f"start of {name}" in section
        assert len(section) > 5_000


def test_many_steps_leave_space_for_the_report() -> None:
    steps = [f"step_{i}" for i in range(30)]
    tasks = {step: _task(step) for step in steps}
    tasks["report"] = _task("report", *steps)

    raw = _reports(Workflow(id="wrk_1", user_request="x", tasks=tasks), 1_000)

    assert len(raw.split("### Task 31")[1]) > 4_900
    assert all(f"start of {step} " in raw for step in steps)
