from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent.constants import STYLE_PRESETS
from app.agent.developer.tools import (
    check_dependencies,
    coder_agent,
    compile_code,
    create_supabase_migration,
    delete_file,
    edit_supabase_migration,
    file_exists,
    get_files,
    get_project_structure,
    install_dependencies,
    list_supabase_migrations,
    planner_agent,
    progress_update,
    read_file,
    request_user_input,
    search_codebase,
    search_content,
    search_files,
    search_symbols,
)
from app.agent.developer.tools.integration_llm_tools import check_integration
from app.agent.developer.tools.supervisor_tools import normal_response
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import extract_project_json_information
from app.agent.tool_only_agent import ToolOnlyAgent
from app.agent.utils import format_presets
from app.memory.code.chat_memory.chat_memory import get_chat_context_with_fallback
from app.services.integrations.integration_types import ACCEPTED_INTEGRATIONS
from app.util.logger import AppLogger


class SupervisorAgentResponse(BaseModel):
    final_message: str


@tool
def final_answer(summary: str) -> dict:
    """
:Description:
    The `final_answer` tool is used to generate the agent's final message in a
    conversation or workflow. It must always be the last tool call issued before
    agent execution ends.

    This tool serves two primary purposes:

    1. Direct Response to User Queries  
       When the user asks a general question (e.g., “What is this project about?” 
       or “What is Supabase?”), the agent should skip planning and other tools 
       and respond directly using a single `final_answer` call.

    2. Final Summary After a Multi-Step Workflow  
       When the agent performs a sequence of internal steps—such as planning, 
       analysis, integration checks, coding, or tool execution—the last step must 
       always be a `final_answer` tool call summarizing the results to the user. 

    This tool:
      - MUST only be called once per agent run.
      - MUST be called last.
      - SHOULD contain the full, user-visible final message.
      - MUST always respond as if talking to user directly.

:Examples:

    ► Example 1 — Direct User Question
        User: “What is this project about?”
        Agent: Calls `final_answer` with a natural language explanation.

    ► Example 2 — Simple Informational Query
        User: “What is Supabase?”
        Agent: Calls `final_answer` describing Supabase in plain language.

    ► Example 3 — End of a Multi-Step Build Process
        (Agent performs planning → coding → deployment steps…)
        Agent: Calls `final_answer` summarizing the completed workflow.

    ► Example 4 — Greeting or Small Talk
        User: “Hey, how are you?”
        Agent: Calls `final_answer` with an appropriate response.

    """
    return {"summary": summary}


class DeveloperSupervisorAgent(ToolOnlyAgent):
    # CODE_MUTATING_TOOLS = {
    #     "coder_agent",
    #     "delete_file",
    #     "install_dependencies",
    #     "create_supabase_migration",
    #     "edit_supabase_migration",
    # }

    STOP_GRAPH_TOOLS = {
        "final_answer",
        "request_user_input"
    }

    def __init__(
        self,
        model: str,
        tool_runtime_args: ToolRuntimeArgs,
        product_document: str | None = None,
    ):
        self.product_document = product_document
        self.chat_history: list[BaseMessage] = []
        
        super().__init__(
            name="developer_supervisor",
            model=model,
            system_prompt_path="developer/supervisor/prompt.txt",
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "zep_memory": lambda x: x["zep_memory"],
                "chat_history": lambda x: x.get("chat_history", []),
                "agent_scratchpad": lambda x: x.get("agent_scratchpad", []),
                "accepted_integrations": lambda x: x["accepted_integrations"],
                "style_presets": lambda x: x["style_presets"],
                "project_setup_basic_information": lambda x: x[
                    "project_setup_basic_information"
                ],
                "project_setup_runtime_dependencies": lambda x: x[
                    "project_setup_runtime_dependencies"
                ],
                "project_setup_dev_dependencies": lambda x: x[
                    "project_setup_dev_dependencies"
                ],
                "product_document": lambda x: x.get("product_document", "N/A") or "N/A",
            },
            max_iterations=150,
            tools=[
                read_file,
                get_files,
                get_project_structure,
                search_codebase,
                search_files,
                search_content,
                search_symbols,
                delete_file,
                # validate_code,
                check_dependencies,
                install_dependencies,
                # e2e_test,
                # ask_secrets,
                file_exists,
                # check_supabase_status,
                #create_supabase_migration,
                #edit_supabase_migration,
                # run_supabase_migrations,
                list_supabase_migrations,
                progress_update,
                request_user_input,
                coder_agent,
                planner_agent,
                compile_code,
                check_integration
            ],
            final_answer_tool=final_answer,
            tool_runtime_args=tool_runtime_args,
        )
        self.logger = AppLogger("app/agent/developer/supervisor", tool_runtime_args["project_id"], tool_runtime_args["chat_session_id"], tool_runtime_args["thread_id"])
        self.requires_build_pipeline = False

    async def ainvoke(self, query: str) -> SupervisorAgentResponse:
        return await self.arun(query)

    async def arun(self, query: str) -> SupervisorAgentResponse:
        # Reset per-run state
        self.requires_build_pipeline = False
        runtime_args: ToolRuntimeArgs = self.tool_runtime_args
        project_info = extract_project_json_information(runtime_args["repo_manager"])

        thread_context = get_chat_context_with_fallback(
            chat_session_id=runtime_args["chat_session_id"],
            user_id=runtime_args["user_id"],
            user_prompt=query,
            summarise=True
        )
        
        formatted_presets = format_presets(STYLE_PRESETS)
        
        final_answer_args = await self.arun_agent(
            {
                "input": f"<REQUEST>{query}</REQUEST>",
                "zep_memory": thread_context,
                "agent_scratchpad": self.agent_scratchpad,
                "chat_history": self.chat_history,
                "accepted_integrations": ACCEPTED_INTEGRATIONS,
                "style_presets": formatted_presets,
                "product_document": self.product_document,
                "project_setup_basic_information": project_info["basic_info"],
                "project_setup_runtime_dependencies": project_info[
                    "runtime_dependencies"
                ],
                "project_setup_dev_dependencies": project_info["dev_dependencies"],
            }
        )
        if not final_answer_args:
            return SupervisorAgentResponse(
                final_message="An error occurred. Please try again.",
            )

        final_response = final_answer_args["summary"]
        self.logger.info(func_name="arun", msg=f"Exited supervisor agent flow, returned with final answer: {final_response}")
        self.chat_history.extend([HumanMessage(query), AIMessage(final_response)])
        
        # return the final answer in dict form
        return SupervisorAgentResponse(final_message=final_response)

    def _after_tool_call(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any):
        super()._after_tool_call(tool_name, tool_args, tool_out)
        
        if tool_name not in self.STOP_GRAPH_TOOLS:
            self.requires_build_pipeline = True

        print("AFTER TOOL CALL",tool_name, self.requires_build_pipeline)
 
