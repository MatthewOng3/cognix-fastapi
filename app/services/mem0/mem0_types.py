from typing import Any, Dict, List, Optional, TypedDict
from pydantic import BaseModel

class Mem0Message(BaseModel):
    content: str
    role: str

class Mem0Memory(TypedDict):
    id: str
    memory: str
    user_id: str
    metadata: Optional[Dict[str, Any]]  # can be None
    categories: List[str]
    created_at: str
    updated_at: str
    expiration_date: str
