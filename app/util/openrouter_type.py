from dataclasses import dataclass
from typing import TypedDict


class OpenRouterMessage(TypedDict):
    role: str
    content: str

@dataclass
class Choice:
    message: dict  # Or a more specific type
    index: int

@dataclass
class OpenRouterResponse:
    id: str
    choices: list[dict]
    created: int
    model: str
    object: str
    system_fingerprint: str | None = None
    usage: dict | None = None

