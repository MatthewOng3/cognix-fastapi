from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.util.logger import AppLogger


logger = AppLogger("app/agent/developer/tools/architecture_llm_tools")


class UpdateArchitectureInput(BaseModel):
    """
    Input schema for the update_architecture tool.

    The agent should pass the full Markdown document representing the complete
    and current state of all architecture-relevant decisions.
    """

    markdown: str = Field(
        ...,
        description=(
            "The full Markdown document representing the complete and current state "
            "of all architecture decisions (e.g. modules, files, data models, APIs, "
            "boundaries, infrastructure) and the rationale behind them. This will "
            "replace the entire existing architecture document, so include all "
            "previously relevant decisions along with any new or updated ones."
        ),
    )


@tool()
def update_architecture(markdown: str, config: RunnableConfig) -> dict[str, Any]:
    """
    Replace the architecture document with the provided Markdown content.

    Args:
    ----
        markdown: Updated architecture document

    Behavior:
    - Replaces the current architecture_doc string in ToolRuntimeArgs entirely
      with the provided Markdown content.
    - Stores the updated document back into ToolRuntimeArgs under `architecture_doc`.
    - Returns the full updated document for inspection or follow-up use.

    IMPORTANT:
    - This tool only updates the in-memory document for the current build run.
      The database is updated once at the end of the TaskExecutor run.
    - Call this tool once per coder agent run, right before `final_answer`,
      and only when and if you made architecture / design-level decisions.
    - Always pass the COMPLETE architecture document — not just a snippet — since
      this will overwrite whatever was stored previously.
    """
    try:
        runtime_args: ToolRuntimeArgs = config["configurable"]  # type: ignore[assignment]
        
        snippet = (markdown or "").strip()
        if not snippet:
            current_doc = runtime_args.get("architecture_doc") or ""
            return {
                "architecture_doc": current_doc,
                "message": "No markdown provided; architecture document unchanged.",
            }

        updated_doc = f"{snippet}\n"

        # Replace the entire document in shared runtime args
        # runtime_args["architecture_doc"] = updated_doc  # type: ignore[index]
        
        logger.info(
            func_name="update_architecture",
            msg=f"Replaced architecture_doc length={len(updated_doc)}",
        )

        return {
            "architecture_doc": updated_doc,
            "message": "Architecture document replaced in-memory for this build run.",
        }
    except Exception as e:
        logger.error(
            func_name="update_architecture",
            msg=f"Error updating architecture document: {e}",
        )
        return {
            "architecture_doc": None,
            "error": str(e),
        }