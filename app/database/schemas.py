from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Literal, Optional, TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from app.agent.builder.supervisor.task_types import BackendContract, TaskContext

# Database Table Schemas

class MessageRole(str, Enum):
    USER = "User"
    AI = "AI"
    SYSTEM = "system"


class ChatHistorySchema(BaseModel):
    """Schema for chat_history table"""

    message_id: int | None = None
    chat_session_id: str
    content: str
    role: MessageRole
    created_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class UserSchema(BaseModel):
    """Schema for users table"""

    user_pk: int
    plan_id: int
    user_id: str
    created_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_login: str | None = None
    credit_balance: float
    is_premium: bool

class ProjectSchema(BaseModel):
    """Schema for projects table"""
    project_id: str
    project_name: str
    user_id: str
    description: str | None = None
    status: str 
    repo_id: str
    repo_url: str
    generated_prd: bool
    document_markdown: str | None
    preview_url: str
    dokku_app_name: str
    created_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    architecture_doc : str | None


class ProjectIntegrationSchema(BaseModel):
    """Schema for projects table"""
    id: int
    project_id: str
    integration_id: str
    user_id: str
    integration_name: str
    access_token: str
    refresh_token: str
    status: str 
    metadata: Dict[str, Any]
    is_active: bool
    created_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

class SessionSchema(BaseModel):
    """Schema for chat_sessions table"""

    id: str
    user_id: str
    project_id: str | None = None
    created_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_activity: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: dict[str, Any] | None = None


class VaultSchema(BaseModel):
    """Schema for vault table"""
    id: str
    name: str #Name we use to identify the secret
    description: str
    secret: str #Secret encrypted
    decrypted_secret: str #Decrypted secret value
    key_id: str
    nonce: dict[str, Any]
    created_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str | None = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
 
class CreditTransactionsSchema(BaseModel):
    """Schema for projects table"""
    id: int
    user_id: str
    amount: float
    balance_after: float
    transaction_type: str
    description: str | None = None
    created_at:  Optional[str] = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: dict[str, Any] | None = None

class ModelUsageLogs(BaseModel):
    """Schema to log LLM Usage"""
    user_id: str
    project_id: str 
    thread_id: str #Identifies a specific langgraph run
    call_id: str #Model run id
    model_name: str
    input_tokens: int
    output_tokens: int
    cost: float 
    currency: Optional[str] = Field(default="USD", description="Currency for cost")
    created_at: Optional[str] = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat()
)

class AgentTasksSchema(BaseModel):
    """Schema for agent_tasks table"""
    id: int #Sequence
    task_id: str
    type: Literal["Backend", "Frontend", "Fullstack"]
    instructions: str
    thread_id: str #Identifies which task run it is part of 
    parent_task_id: Optional[int] # References to parent task if its a subtask
    context: "TaskContext"
    contract: Optional["BackendContract"]
    created_at:str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

class UserProductionDeployment(BaseModel):
    """Schema for user production deployments"""
    id: str                         # UUID
    project_id: str
    prod_dokku_status: Literal["none", "created", "ready"] = "none"
    prod_app_name: Optional[str] = None
    prod_url: Optional[str] = None
    last_deploy_status: Optional[Literal["success", "failed", "in_progress"]] = None
    last_deploy_at: Optional[datetime] = None
    last_deploy_error: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    
class UserProductionDeploymentHistory(BaseModel):
    """Schema for user production deployment history"""
    id: str
    project_id: str
    image_tag: str
    deploy_status: Literal["success", "failed", "in_progress"] = "in_progress"
    deploy_started_at: Optional[datetime] = None
    deploy_finished_at: Optional[datetime] = None
    error_message: Optional[str] = None