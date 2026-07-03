from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from platform import architecture
from typing import List, TypedDict, TypeVar

from app.services.github.repo_manager import RepoManager
from app.util.llm_event_streamer import LlmEventStreamer

T = TypeVar("T")


def run_async_from_sync(async_func: Callable[..., Awaitable[T]], *args, **kwargs) -> T:
    """Helper function to call async functions from sync methods.

    Handles cases where an event loop might already be running by using
    asyncio.run() when safe to do so.

    Args:
    ----
        async_func: The async function to call
        *args: Positional arguments to pass to the function
        **kwargs: Keyword arguments to pass to the function

    Returns:
    -------
        The result of the async function call

    """
    try:
        # Check if there's already a running event loop
        asyncio.get_running_loop()
        # If we get here, there's already a loop running
        # This is a limitation - we can't safely run async from sync in this case
        raise RuntimeError(
            "Cannot run async function from sync context when event loop is already running. "
            "Consider making the calling function async instead.",
        )
    except RuntimeError:
        # No loop is running, safe to use asyncio.run()
        return asyncio.run(async_func(*args, **kwargs))


class ToolRuntimeArgs(TypedDict):
    project_id: str
    chat_session_id: str
    user_id: str
    repo_id: int
    repo_manager: RepoManager
    streamer: LlmEventStreamer
    thread_id: str
    env_vars: List[str]
    architecture_doc: str | None
