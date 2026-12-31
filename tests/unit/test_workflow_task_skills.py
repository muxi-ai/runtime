"""Every workflow task gets the instructions of the skills that it requires."""

from muxi.runtime.datatypes.resilience import ErrorSeverity, ErrorType
from muxi.runtime.datatypes.workflow import SkillRef, SubTask
from muxi.runtime.formation.skills.skill_manager import SkillManager
from muxi.runtime.formation.workflow.resilient_executor import ResilientWorkflowExecutor


class _Agent:
    agent_id = "writer"

    def __init__(self) -> None:
        self.prompts = []

    async def process_message(self, message, **kwargs):
        self.prompts.append(message)
        return "done"


class _Overlord:
    rce_client = None

    def __init__(self, skill_manager: SkillManager) -> None:
        self.skill_manager = skill_manager


async def test_later_tasks_and_the_fallback_get_the_instructions_too(tmp_path) -> None:
    folder = tmp_path / "pdf"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: pdf\ndescription: Make a PDF\n---\nHow to make a PDF"
    )
    skills = SkillManager(skills_dir=tmp_path)
    skills.load_public_skills(["pdf"])
    agent = _Agent()
    executor = ResilientWorkflowExecutor(agent_registry={"writer": agent})
    executor.overlord = _Overlord(skills)

    for number in ("1", "2"):
        task = SubTask(
            id=number,
            description="Write the report",
            required_capabilities=["writing"],
            required_skills=[SkillRef(name="pdf")],
        )
        await executor._execute_task_with_agent(task, agent, {"session_id": "session"})

    # A tool timeout asks the agent again, without tools
    await executor._apply_recovery_strategy(
        task=task,
        agent=agent,
        context={"session_id": "session"},
        error_info={
            "type": ErrorType.NETWORK_TIMEOUT,
            "severity": ErrorSeverity.MEDIUM,
            "message": "Timeout",
            "details": "Tool timeout",
            "retry_count": 1,
        },
        recovery_strategy=None,
    )

    assert ["How to make a PDF" in str(prompt) for prompt in agent.prompts] == [
        True,
        True,
        True,
    ]
