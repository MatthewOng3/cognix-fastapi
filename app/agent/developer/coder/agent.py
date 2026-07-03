import json
from typing import List, Optional
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent.developer.tools import (
    check_dependencies,
    create_file,
    create_supabase_migration,
    delete_file,
    edit_file,
    edit_supabase_migration,
    file_exists,
    install_dependencies,
    read_file,
)
from app.agent.developer.tools.file_system_llm_tools import enhanced_edit_file
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import (
    extract_project_json_information,
)
from app.agent.tool_only_agent import ToolOnlyAgent


class DeveloperCoderAgentResponse(BaseModel):
    summaries: list[str]
    pending_integration: bool


@tool
def final_answer(summary: str) -> dict[str, str]:
    """Use this tool to provide a final response to the user.
    With natural language, summarize the changes you made, why you made them, how they fulfil the user's request and include any other information that might be to keep track of in the future.
    Your answer should be a brief, concise paragraph, with a focus on the changes made to the codebase, such as file paths and a brief explanation of what the changes to the file were.
    """
    return {"summary": summary}


class DeveloperCoderAgent(ToolOnlyAgent):
    def __init__(self, model: str, tool_runtime_args: ToolRuntimeArgs):
        super().__init__(
            name="developer_coder",
            model=model,
            system_prompt_path="developer/coder/prompt.txt",
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "chat_history": lambda x: x["chat_history"],
                "file_snippets": lambda x: x["file_snippets"],
                "env_vars": lambda x: x["env_vars"],
                "agent_scratchpad": lambda x: x.get("agent_scratchpad", []),
            },
            max_iterations=50,
            tools=[
                file_exists,
                read_file,
                create_file,
                edit_file,
                enhanced_edit_file,
                delete_file,
                # validate_code,
                check_dependencies,
                install_dependencies,
                create_supabase_migration,
                edit_supabase_migration,
            ],
            final_answer_tool=final_answer,
            tool_runtime_args=tool_runtime_args,
        )
        
      
        self.model = model
        self.user_id = tool_runtime_args["user_id"]
        self.project_id = tool_runtime_args["project_id"]
        self.repo_id = tool_runtime_args["repo_id"]

        self.chat_history: list[BaseMessage] = []
        self.summaries: list[str] = []
        self.env_vars = tool_runtime_args["env_vars"]
 
    def invoke(self, instruction: str, context: str) -> str:
        final_answer_args = self.run_agent({
            "input": f"<Instruction>{instruction}</Instruction><Context>{context}</Context>",
            "chat_history": self.chat_history,
            "agent_scratchpad": self.agent_scratchpad
        })
        self.tool_runtime_args["repo_manager"].update_vectors()

        summary = None
        if final_answer_args:
            summary = final_answer_args["summary"]

        return summary if summary else "No response from coder agent."

    async def ainvoke(self, instruction: str, context: str, style_kit:str = None) -> str:

        final_answer_args = await self.arun_agent({
            "input": f"<Instruction>{instruction}</Instruction><Context>{context}</Context><Style Kit>{style_kit or ''}</Style Kit>",
            "chat_history": self.chat_history,
            "agent_scratchpad": self.agent_scratchpad,
            "file_snippets": [],
            "env_vars": self.env_vars
        })
        
        self.tool_runtime_args["repo_manager"].update_vectors()

        summary = None
        if final_answer_args:
            summary = final_answer_args["summary"]

        return summary if summary else "No response from coder agent."

    async def old_ainvoke(self, goal: str, tasks: list[str], one_pass: bool = True) -> DeveloperCoderAgentResponse:
        print(f"Starting agent with goal {goal}")
        if one_pass:
            combined_tasks = "- " + "\n- ".join(tasks)
            print(f"\nExecuting tasks: \n{combined_tasks}")
            await self.run(
                f"""<Goal>{goal}</Goal><Instruction>{combined_tasks}</Instruction><Context></Context><webview_console_logs></webview_console_logs>""",
            )
        else:
            for task in tasks:
                print(f"\nExecuting task: {task}\n")
                # TODO (Elijah) Move GOAL to system prompt instead of user.
                await self.run(
                    f"""<Goal>{goal}</Goal><Instruction>{task}</Instruction><Context></Context><webview_console_logs></webview_console_logs>""",
                )
        self.tool_runtime_args["repo_manager"].update_vectors()
        return DeveloperCoderAgentResponse(summaries=self.summaries, pending_integration=self.pending_integration)

    async def run(self, user_prompt: str):
        project_info = extract_project_json_information(self.tool_runtime_args["repo_manager"])
        final_answer_args = await self.run_agent({
                "input": user_prompt,
                # TODO Replace this with the zep history or whatever here.
                "chat_history": self.chat_history,
                "agent_scratchpad": self.agent_scratchpad,

                "project_setup_basic_information": project_info["basic_info"],
                "project_setup_runtime_dependencies": project_info["runtime_dependencies"],
                "project_setup_dev_dependencies": project_info["dev_dependencies"],
            })

        summary = None
        if final_answer_args:
            summary = final_answer_args["summary"]

        # add the final output to the chat history, we only add the "answer" field
        self.chat_history.extend([
            HumanMessage(content=user_prompt),
            AIMessage(content=summary if summary else "No answer found"),
        ])
        if summary is not None:
            self.summaries.append(summary)
