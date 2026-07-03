
from pydantic import BaseModel


class UserProjectData(BaseModel):
    """Generic model on important data surrounding user"""
    user_id: str
    email: str
    chat_session_id: str
