import json
from typing import TypedDict

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel


from app.agent.builder.config import QUICK_LLM_MODEL
from app.agent.utils import load_prompt
from app.llms.get_llm import get_openrouter_llm


class CommitMessage(BaseModel):
    message: str


COMMIT_MESSAGE_LLM_MODEL = QUICK_LLM_MODEL

prompt_template = ChatPromptTemplate.from_messages([
    ("system", load_prompt("developer/commit_message_llm/system_prompt.txt")),
    ("human", load_prompt("developer/commit_message_llm/user_prompt.txt")),
])


def create_commit_message(changes: list[str], initial_task: str | None = None):
    try:
        llm = get_openrouter_llm(model=COMMIT_MESSAGE_LLM_MODEL).with_structured_output(CommitMessage)
        response = llm.invoke(
            prompt_template.invoke(
                {
                    "changes": "\n- ".join(changes),
                    "initial_task": initial_task or "N/A",
                },
            ).to_messages(),
        )
        commit_message = getattr(response, "message", "Updated codebase")
        print("Commit message", commit_message)
        return commit_message
    except Exception as e:
        print("Error (create_commit_message): ", e)
        return "Updated codebase"


class ProjectJsonInformation(TypedDict):
    basic_info: str
    runtime_dependencies: str
    dev_dependencies: str

def extract_project_json_information(repo_manager) -> ProjectJsonInformation:
    package_json_raw_content = repo_manager.read_file("package.json")
    details = json.loads(package_json_raw_content)

    return {
        "basic_info": f"""
        - name {getattr(details, "name", "N/A")}
        - version {getattr(details, "version", "N/A")}
        - type {getattr(details, "type", "module")}
        - scripts {getattr(details, "scripts", {})}""".strip(),
        "runtime_dependencies": json.dumps(getattr(details, "dependencies", {})),
        "dev_dependencies": json.dumps(getattr(details, "devDependencies", {})),
    }
