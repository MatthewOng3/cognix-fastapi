from typing import List

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.agent.builder.supervisor.task_types import SupervisorCoderAgentTask


class GenerateTasksInput(BaseModel):
    """Input schema for the generate_tasks tool."""
    user_message: str = Field(
        description="Brief message (3-4 sentences) to show the user summarizing what you researched and what tasks you are generating. "
                    "Write as if talking directly to the user. Never mention internal operations."
    )
    summary: str = Field(
        description="Detailed past-tense narrative summary of all tasks and subtasks generated. "
                    "Used as memory for future context retrieval. Must mention specific pages, files, and features involved."
    )
    task_list: List[SupervisorCoderAgentTask] = Field(
        description="Structured list of tasks for developer agents to implement. "
                    "Each task follows the SupervisorCoderAgentTask schema with type, instructions, context, subtasks, and contract."
    )


@tool(args_schema=GenerateTasksInput)
def generate_tasks(
    user_message: str,
    summary: str,
    task_list: List[SupervisorCoderAgentTask],
) -> str:
    """
    Generate structured implementation tasks for developer agents.

    This tool is the FINAL tool call in your workflow. Call it ONLY after you have completed
    all necessary research (reading files, searching codebase, checking integrations).

    When to call this tool:
    - After completing research for a development request (build, create, add, modify, fix)
    - NEVER for questions, greetings, or informational requests (use final_answer instead)

    The task_list must follow the SupervisorCoderAgentTask schema exactly:
    - Each task has type (Backend/Frontend/Fullstack), instructions, context, subtasks, and contract
    - Subtasks are one level deep only, no recursive nesting
    - No two subtasks should modify the same file (race condition prevention)
    - Use empty string/array/dict for fields not needed (never null)

    Smart complexity:
    - Simple requests (install package, change color) → 1 task, no subtasks
    - Medium requests (add page, modify feature) → 1-2 tasks with subtasks
    - Complex requests (new feature, full-stack) → multiple tasks with subtasks

    Summary argument should be the summary of all the tasks together in one string
    """
    print("GENERATE TASKS TOOL CALL ARGS: USER MESSAGE", user_message, "TASK LIST ",task_list, "SUMMARY", summary)
    return f"Generated {len(task_list)} tasks successfully."


@tool
def final_answer(summary: str) -> dict:
    """
    The final_answer tool generates the agent's final message to the user.
    It must always be the last tool call before agent execution ends.

    Use this tool for:
    1. Direct responses to user questions, greetings, or informational queries
    2. Final summary after research when NO build/development tasks are needed

    This tool:
    - MUST only be called once per agent run
    - MUST be called last
    - SHOULD contain the full, user-visible final message
    - MUST respond as if talking to user directly
    - Must be a brief summary around 3 to 4 sentences MAXIMUM

    Examples:
    - User asks "What is this project about?" → Call final_answer with explanation
    - User says "Hey, how are you?" → Call final_answer with greeting response
    - User asks "What frameworks can you use?" → Call final_answer with answer
    """
    print("FINAL ANSWER TOOL CALLED SUMMARY", summary)
    return {"summary": summary}
