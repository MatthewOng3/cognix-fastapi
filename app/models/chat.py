import uuid
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class ChatUserMessageRequest(BaseModel):
    """:Description:
    Request model for chat interactions with Builder AI. Defines what we should receive in the request body.
    
    """

    user_id: str = Field(..., min_length=1, description="User ID is required")
    message: str = Field(..., min_length=1, description="Message content is required")
    project_id: str
    chat_session_id: str = Field(default_factory=lambda: f"session_{uuid.uuid4().hex[:8]}")
    product_doc: Optional[str] = None  

    @field_validator("user_id")
    def validate_user_id(cls, v):
        """Validate that user_id is not empty"""
        if not v or v.strip() == "":
            raise ValueError("user_id cannot be empty or null")
        return v.strip()

    @field_validator("message")
    def validate_message(cls, v):
        """Validate that message is not empty"""
        if not v or v.strip() == "":
            raise ValueError("message cannot be empty or null")
        return v.strip()

    @field_validator("chat_session_id")
    def ensure_session_id(cls, v):
        """Ensure chat_session_id is always a string"""
        if v is None:
            raise ValueError("chat_session_id cannot be empty or null")
        return str(v)  # Convert to string if it's not already

class ChatResponse(BaseModel):
    """Response model for chat interactions"""

    message: str
    success: bool = True
    error: str | None = None
    metadata: dict[str, Any] | None = None

class Role(str, Enum):
    USER = "user"
    AI_ASSISTANT = "assistant"

class ZepMessage(BaseModel):
    role: str
    role_type: str
    content: str

class AddMessagesZep(BaseModel):
    """Input for Adding message to memory"""

    chat_session_id: str
    email: str
    messages: list[ZepMessage]


