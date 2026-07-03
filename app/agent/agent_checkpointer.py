# supabase_checkpointer.py
import asyncio
import uuid
from dataclasses import asdict, is_dataclass
from enum import Enum
from typing import Any, Optional, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)

from app.supabase.server import supabase
from app.util.logger import AppLogger


class SupabaseCheckpointer(BaseCheckpointSaver):
    """
    Persist LangGraph checkpoints to Supabase for observability and workflow resume.

    Important distinction:
    - `aput(...)` always writes checkpoints.
    - `aget_tuple(...)` only reads checkpoints when `resume_enabled=True`.
    """

    def __init__(
        self,
        table: str = "agent_checkpoints",
        resume_node: str | None = None,
        resume_enabled: bool = False,
    ):
        self.client = supabase
        self.table = table
        self.resume_node = resume_node
        self.resume_enabled = resume_enabled
        self.logger = AppLogger("app/agent/agent_checkpointer -- SupabaseCheckpointer")

    def get_thread_state(self, thread_id: str):
        query = (
            self.client.table(self.table)
            .select("*")
            .eq("thread_id", thread_id)
            .order("created_at", desc=False)
        )
        res = query.limit(1).execute()
        rows = res.data or []

        if not rows:
            print("No checkpoint state found for this thread_id.")
            return None

        row = rows[0]
        state = row["state"] or {}
        print("[get_thread_state]: State", state)
        return state.get("__start__")

    async def aget_tuple(self, config) -> Optional[CheckpointTuple]:
        """
        Fetch a checkpoint for a given run only when resume is explicitly enabled.
        """
        if not self.resume_enabled:
            print("Resume disabled for this run - skipping checkpoint load.")
            return None

        thread_id = config["configurable"]["thread_id"]
        print(f"In aget_tuple for thread_id: {thread_id}")
        print(f"Resume node: {self.resume_node or 'latest checkpoint'}")

        query = self.client.table(self.table).select("*").eq("thread_id", thread_id)

        if self.resume_node:
            query = query.eq("checkpoint->channel_values->>current_stage", self.resume_node)

        query = query.order("created_at", desc=True)
        res = query.limit(1).execute()
        rows = res.data or []

        if not rows:
            print(f"No checkpoint found for thread_id: {thread_id}")
            return None

        row = rows[0]
        print("Checkpoint row loaded for resume", row.get("checkpoint_id"))

        return CheckpointTuple(
            config=config,
            checkpoint=row["state"],
            metadata=row.get("metadata") or {},
            parent_config=None,
        )

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """
        Persist a new checkpoint to Supabase for a given run.
        """
        thread_id = config["configurable"]["thread_id"]
        checkpoint_id = str(uuid.uuid4())

        state = self._extract_agent_state(checkpoint)

        payload = {
            "thread_id": thread_id,
            "checkpoint_id": checkpoint_id,
            "state": state,
        }

        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                lambda: self.client.table(self.table).upsert(payload).execute(),
            )
        except Exception as e:
            self.logger.error(func_name="aput", msg=f"Error during aput upsert: {e}")

        return config

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """
        LangGraph calls this to store partial writes. We don't persist them separately.
        """
        return

    def _extract_agent_state(self, checkpoint: Checkpoint) -> dict:
        raw = checkpoint["channel_values"]
        return self._make_json_safe(raw)

    def _make_json_safe(self, value):
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value

        if isinstance(value, Enum):
            return value.value

        if isinstance(value, dict):
            return {k: self._make_json_safe(v) for k, v in value.items()}

        if isinstance(value, (list, tuple)):
            return [self._make_json_safe(item) for item in value]

        if hasattr(value, "model_dump"):
            return self._make_json_safe(value.model_dump())

        if is_dataclass(value):
            return self._make_json_safe(asdict(value))

        if hasattr(value, "__dict__"):
            return self._make_json_safe(vars(value))

        return str(value)
