from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.graph import add_messages
from openai.types.chat import ChatCompletion
from pydantic import BaseModel

# Define a type alias for agent/user messages
AgentMessage = BaseMessage  # or Union[HumanMessage, AIMessage] if you want to be explicit


class AgentState(TypedDict):
    """:Description:
    Agent state definition
    """
    
    # List of LangChain message objects (HumanMessage or AIMessage)
    messages: Annotated[list[AgentMessage], add_messages]
    chat_session_id: str
    user_id: str
    user_message: HumanMessage  # or HumanMessage, but AgentMessage is more general
    supervisor_agent: ChatCompletion | None
    coder_agent: AIMessage | None
    project_id: str
    memory_summary: str  # Summary of conversations between specific user and agent
    status: Literal["SUPERVISOR", "DEVELOPER", "MEMORY_UPDATE", "COMPLETED", "FAILED"] #Status of outcome of workflow if it failed, or which stage is it at.

class PlannerState(TypedDict):
    """:Description:
    Agent state definition
    """
    # List of LangChain message objects (HumanMessage or AIMessage)
    messages: Annotated[list[AgentMessage], add_messages]
    chat_session_id: str
    user_id: str
    user_message: HumanMessage  # or HumanMessage, but AgentMessage is more general
    project_id: str
    memory_summary: str  # Summary of conversations between specific user and agent
    status: Literal["MEMORY_UPDATE", "COMPLETED", "FAILED"] #Status of outcome of workflow if it failed, or which stage is it at.

class AgentBaseArgs(TypedDict):
    project_id: str
    chat_session_id: str
    user_id: str
    repo_id: int | None
    thread_id: str

AgentID = Literal[
    "product_agent",
    "supervisor_research",
    "developer_frontend",
    "developer_backend",
    "supervisor_task_agent"
]


@dataclass
class CachedFile:
    """Represents a cached file with metadata."""
    path: str
    content: str
    size_bytes: int
    cached_at: datetime
    read_count: int = 0  # Track how often it's used