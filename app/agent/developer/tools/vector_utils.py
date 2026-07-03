import re
from typing import TypedDict

from langchain.schema import HumanMessage, SystemMessage
from pydantic import BaseModel

 
from app.agent.builder.config import QUICK_LLM_MODEL
from app.agent.utils import load_prompt
from app.llms.get_llm import get_openrouter_llm
from app.services.pinecone.vector import FileMetadata


class StaticFileMetadata(TypedDict):
    file_path: str
    defined_symbols: list[str]
    depends_on: list[str]
    excerpt: str

class DynamicFileMetadata(BaseModel):
    purpose: str
    features: list[str]
    keywords: list[str]

DYNAMIC_FILE_METADATA_MODEL = QUICK_LLM_MODEL

def extract_js_ts_metadata(file_path: str, content: str) -> StaticFileMetadata:
    """Extract basic metadata from JS/TS/TSX/HTML/CSS files."""
    #TODO Use AST or abstract syntax tree
    defined_symbols = []
    depends_on = []

    # Extract defined functions or components
    function_regex = r"(function|const|let|var|class)\s+([a-zA-Z0-9_]+)"
    defined_symbols += [match[1] for match in re.findall(function_regex, content)]

    # Extract imports
    import_regex = r"(?:import|require)\s+(?:.*?from\s+)?['\"]([^'\"]+)['\"]"
    depends_on += re.findall(import_regex, content)

    # Excerpt
    excerpt = "\n".join(content.strip().splitlines()[:5])

    return {
        "file_path": file_path,
        "defined_symbols": list(set(defined_symbols)),
        "depends_on": list(set(depends_on)),
        "excerpt": excerpt,
    }

def create_file_vector_metadata(file_path: str, content: str) -> FileMetadata:
    llm = get_openrouter_llm(model=DYNAMIC_FILE_METADATA_MODEL).with_structured_output(DynamicFileMetadata)
    response = llm.invoke([
        SystemMessage(content=load_prompt("developer/embedding_metadata_llm/prompt.txt")),
        HumanMessage(content=f"<file_path>{file_path}</file_path><file_content>{content[:25000]}</file_content>"),
    ])

    # TODO Extend for other file types.
    static_file_metadata = extract_js_ts_metadata(file_path, content)

    return FileMetadata(
        file_path=file_path,
        defined_symbols=static_file_metadata["defined_symbols"],
        depends_on=static_file_metadata["depends_on"],
        excerpt=static_file_metadata["excerpt"],
        purpose=getattr(response, "purpose", []),
        features=getattr(response, "features", []),
        keywords=getattr(response, "keywords", []),
    )
