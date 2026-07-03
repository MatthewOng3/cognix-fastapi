
from typing import Literal, NotRequired, TypedDict


class FileMetadataToolArgs(TypedDict):
    file_path: str
    content: str
    purpose: str #What is the purpose of this file in natural language
    features: list[str] #What app features this file is involved in
    keywords: list[str] #Keywords to search for in the file
    dependencies: list[str] # Imported files/dependencies

class FileMetadata(TypedDict):
    file_path: str
    purpose: str #What is the purpose of this file in natural language
    features: list[str] #What app features this file is involved in
    keywords: list[str] #Keywords to search for in the file
    defined_symbols: list[str] # Class, types, interfaces, etc
    dependencies: list[str] # Imported files/dependencies

class FileRecord(FileMetadata):
    id: str
    embedding_text: str #Key shoud match the pinecone index field set on the dashboard
    project_id: str
    record_type: Literal["file"]
    language: NotRequired[str]
    extension: NotRequired[str]


class ChunkRecord(TypedDict):
    id: str
    record_type: Literal["chunk"]
    project_id: str
    file_path: str
    embedding_text: str
    content: str
    purpose: str
    features: list[str]
    keywords: list[str]
    defined_symbols: list[str]
    dependencies: list[str]
    chunk_index: int
    chunk_kind: str
    start_line: int
    end_line: int
    symbol: NotRequired[str]
    language: NotRequired[str]
    extension: NotRequired[str]
