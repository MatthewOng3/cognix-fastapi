from typing import Any, List, Optional, Union

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent.base_tool_agent import AgentConfig, BaseToolAgent, ToolCallHistoryObject
from app.agent.constants import STYLE_PRESETS
from app.agent.developer.tools import (
    file_exists,
    get_files,
    get_project_structure,
    list_supabase_migrations,
    progress_update,
    read_file,
    request_user_input,
    search_codebase,
    search_content,
    search_files,
    search_symbols,
)
from app.agent.developer.tools.integration_llm_tools import check_integration
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import extract_project_json_information
from app.agent.file_cache import FileCache
from app.agent.tool_only_agent import ToolOnlyAgent
from app.agent.utils import format_presets
from app.memory.code.chat_memory.chat_memory import get_chat_context_with_fallback
from app.services.integrations.integration_types import ACCEPTED_INTEGRATIONS, IntegrationService
from app.util.logger import AppLogger


class SupervisorAgentResponse(BaseModel):
    final_message: str

class ResearchAgentResponse(BaseModel):
    user_response: str
    research_result: Optional[List[ToolCallHistoryObject]]#Optional[List[Union[AIMessage, ToolMessage, HumanMessage]]] # Context for task generator agent 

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
       When the agent performs a sequence of internal steps—such as research, analysis, integration checks, the last step must 
       always be a `final_answer` tool call summarizing the results to the user. 

    This tool:
      - MUST only be called once per agent run.
      - MUST be called last.
      - SHOULD contain the full, user-visible final message.
      - MUST always respond as if talking to user directly.
      - Must be a brief summary around 3 to 4 sentences MAXIMUM.
    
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


class ResearchAgent(BaseToolAgent):
    
    STOP_GRAPH_TOOLS = {
        "final_answer",
        "request_user_input"
    }

    def __init__(
        self,
        model: str,
        tool_runtime_args: ToolRuntimeArgs,
        file_cache: FileCache,
        product_document: str | None = None,
    ):
        self.product_document = product_document
        self.chat_history: list[BaseMessage] = []
        
        super().__init__(
            name="supervisor_research",
            model=model,
            system_prompt_path="builder/supervisor/research/research_prompt.txt",
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "initial_context": lambda x: x.get("initial_context"),
                "chat_history": lambda x: x.get("chat_history", []),
                "agent_scratchpad": lambda x: x.get("agent_scratchpad", []),
                "accepted_integrations": lambda x: x["accepted_integrations"],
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
            max_iterations=8,
            tools=[
                read_file,
                get_files,
                get_project_structure,
                search_codebase,
                search_files,
                search_content,
                search_symbols,
                # ask_secrets,
                file_exists,
                # check_supabase_status,
                # list_supabase_migrations,
                progress_update,
                request_user_input,
                check_integration
            ],
            final_answer_tool=final_answer,
            tool_runtime_args=tool_runtime_args,
            tool_calls_to_exclude_history=["progress_update", "final_answer", "request_user_input"],
            agent_config=AgentConfig(include_tool_output_history=True)
        )
        self.logger = AppLogger("app/agent/builder/supervisor/research/research_agent", tool_runtime_args["project_id"], tool_runtime_args["chat_session_id"], tool_runtime_args["thread_id"])
        self.requires_build_pipeline = False
        self.task_generation = True
        self.file_cache = file_cache
        

    async def ainvoke(self, query: str, vector_context: str) -> ResearchAgentResponse:
        return await self.arun(query, vector_context)

    async def arun(self, query: str, vector_context: str) -> ResearchAgentResponse:
        """
        :Description: 
            Runs the research agent with tool calls. 
        
        :Returns:
            user_response - Essentially like final answer, returns response to be sent to user 
            research_results - Agent scratch pad which holds all the tool call outputs of research into what context is needed for task generation. 
        """
        # Reset per-run state
        self.requires_build_pipeline = False
        runtime_args: ToolRuntimeArgs = self.tool_runtime_args
        project_info = extract_project_json_information(runtime_args["repo_manager"])

        thread_context = self.get_agent_memory(
            query,
            ['supervisor_research', 'supervisor_task_agent', 'product_agent', 'developer_backend']
        )
        print("RESEARCH AGENT THREAD CONTEXT", thread_context)

        final_answer_args = await self.arun_agent(
            {
                "input": f"<USER REQUEST>{query}<USER /REQUEST>",
                "initial_context": vector_context,
                "agent_scratchpad": self.agent_scratchpad,
                "chat_history": thread_context,
                "accepted_integrations": ACCEPTED_INTEGRATIONS,
                "product_document": self.product_document,
                "project_setup_basic_information": project_info["basic_info"],
                "project_setup_runtime_dependencies": project_info[
                    "runtime_dependencies"
                ],
                "project_setup_dev_dependencies": project_info["dev_dependencies"],
            }
        )
        
        if not final_answer_args:
            return ResearchAgentResponse(
                user_response="An error occurred. Please try again.",
            )

        
        #final_response = final_answer_args["summary"]
        # Extract the actual string from the summary dict
        if isinstance(final_answer_args, dict):
            final_response_text = final_answer_args.get("summary")
        else:
            final_response_text = str(final_answer_args)
            
        self.logger.info(func_name="arun", msg=f"Exited research agent flow, returned with final answer: {final_response_text}")
        
        #Record memory
        self.chat_history.extend([HumanMessage(query), AIMessage(final_response_text)])
        self.process_agent_memory([AIMessage(final_response_text)]) #TODO Could look at adding tools to each agent memory?

        #TODO Modify this to be cleaner, currently just chekcing if final answer is onlyt tool we called meaning we respond to user. 
        if len(self.tool_call_history) == 1 and 'final_answer' in self.tool_call_history:
            self.task_generation = False
    
        # Return the outputs of the tool 
        return ResearchAgentResponse(
            user_response=final_response_text,
            research_result=self.tool_call_history
        )

    def should_stop_on_tool_result(
        self, 
        tool_name: str, 
        tool_args: dict[str, Any], 
        tool_out: Any
    ) -> tuple[bool, Optional[str]]:
        """
        :Description:
            Method to define custom stop conditions for an agent flow. 
            1. check_integration tool should stop if we agent requests an integration to be setup before continuing. 
        
        :Returns:
            tuple: (should_stop, final_answer_args_override)
        """
        # Example: Stop if integration doesn't exist
        if tool_name == "check_integration" and isinstance(tool_out, dict):
            if not tool_out.get("integration_exists", False):
                self.task_generation = False
                # Return fully formatted response
                # return True, {
                #     "summary": (

                #         f"Before I can continue, you'll need to connect to {tool_out.get('integration_name', 'the required service')}. "
                #         "Once that's done, I'll be able to proceed smoothly 🚀."
                #     ),
                #     "requires_integration": tool_out.get("integration_name"),
                #     "setup_url": tool_out.get("setup_url")
                # }
                return True, (
                    f"Before I can continue, you'll need to connect to {tool_out.get('integration_name', 'the required service')}. "
                    "Once that's done, I'll be able to proceed smoothly 🚀."
                )
        return False, None
        
    def _after_tool_call(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any):
        super()._after_tool_call(tool_name, tool_args, tool_out)
        
        #If we ever get a tool call where the tool name is not just final answer , as final answer
        #is always last, meaning agent has decided to build
        if tool_name not in self.STOP_GRAPH_TOOLS:
            self.requires_build_pipeline = True
        
        # ✅ Cache file contents after read_file tool calls
        if tool_name == 'read_file':
            file_path = tool_args.get('file_path')
            if file_path and isinstance(tool_out, str) and not tool_out.startswith("Error:"):
                # Successfully read file - add to cache
                if self.file_cache.set(file_path, tool_out):
                    self.logger.info(
                        func_name="_after_tool_call",
                        msg=f"[CACHE] Cached {file_path} ({len(tool_out)} bytes)"
                    )
                else:
                    self.logger.warning(
                        func_name="_after_tool_call",
                        msg=f"[CACHE] Failed to cache {file_path} (cache full)"
                    )
                    
        #Make this a tool to swap the flag
        if tool_name in ['trigger_task_generation']:
            self.task_generation = True

        #If we get a tool call where tool name is list_supabase_migrations or search supabase migrations
        #Record output in a variable to be used by task generation agent.
        if tool_name == 'search_migration_history':
            print()
        
        #Add check integration output to state, use this to track instead of adding record to DB
        # if tool_name == 'check_integration':
        #     tool_args as {"service_name": IntegrationService}
