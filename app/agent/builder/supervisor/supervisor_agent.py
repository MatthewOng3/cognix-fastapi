from typing import Any, List, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel

from app.agent.base_tool_agent import AgentConfig, BaseToolAgent, ToolCallHistoryObject
from app.agent.builder.supervisor.task_types import SupervisorCoderAgentTask
from app.agent.builder.supervisor.tools.supervisor_tools import final_answer
from app.agent.constants import STYLE_PRESETS
from app.agent.tools import (
    file_exists,
    get_files,
    get_project_structure,
    progress_update,
    read_file,
    request_user_input,
    search_codebase,
    search_content,
    search_files,
    search_symbols,
    check_integration,
    get_impacted_files,
    generate_tasks
)
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import extract_project_json_information
from app.agent.file_cache import FileCache
from app.agent.utils import format_presets, load_prompt
from app.database.operations import DatabaseOperations
from app.services.integrations.integration_types import ACCEPTED_INTEGRATIONS
from app.util.logger import AppLogger


class SupervisorAgentResponse(BaseModel):
    user_response: str
    task_list: List[SupervisorCoderAgentTask]
    task_summary: str
    research_result: Optional[List[ToolCallHistoryObject]] = None


class SupervisorAgent(BaseToolAgent):
    """
    Combined research + task generation agent.

    Replaces the separate ResearchAgent and TaskAgent with a single agent that:
    1. Reviews vector search context
    2. Conditionally uses research tools (read_file, search_codebase, etc.)
    3. Checks integrations as needed
    4. Generates structured tasks via the generate_tasks stop tool

    For questions/greetings, calls final_answer instead (no tasks generated).
    """

    # Tools that indicate the agent should NOT proceed to build pipeline
    STOP_GRAPH_TOOLS = {
        "final_answer",
        "request_user_input",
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
            name="supervisor",
            model=model,
            system_prompt_path="builder/supervisor/supervisor_prompt.txt",
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "initial_context": lambda x: x.get("initial_context"),
                "chat_history": lambda x: x.get("chat_history", []),
                "agent_scratchpad": lambda x: x.get("agent_scratchpad", []),
                "accepted_integrations": lambda x: x["accepted_integrations"],
                "project_setup_basic_information": lambda x: x["project_setup_basic_information"],
                "project_setup_runtime_dependencies": lambda x: x["project_setup_runtime_dependencies"],
                "project_setup_dev_dependencies": lambda x: x["project_setup_dev_dependencies"],
                "product_document": lambda x: x.get("product_document", "N/A") or "N/A",
                "style_presets": lambda x: x["style_presets"],
                "integrations": lambda x: x["integrations"],
                "task_limit": lambda x: x["task_limit"],
                "subtask_limit": lambda x: x["subtask_limit"],
                "architecture_document": lambda x: x.get("architecture_document", "") or "",
                "first_draft_prompt": lambda x: x.get("first_draft_prompt", "") or "",
                "project_structure": lambda x: x.get("project_structure", "") or ""
            },
            max_iterations=15,
            tools=[
                # read_file,
                # get_files,
                search_codebase,
                #search_files,
                search_content,
                search_symbols,
                #file_exists,
                get_impacted_files,
                progress_update,
                request_user_input,
                check_integration,
                generate_tasks,
            ],
            final_answer_tool=final_answer,
            tool_runtime_args=tool_runtime_args,
            tool_calls_to_exclude_history=[
                "progress_update", "final_answer", "request_user_input", "generate_tasks"
            ],
            agent_config=AgentConfig(
                include_tool_output_history=True,
                stop_tool_names=["generate_tasks"],
                exclude_stream_tool_names=['generate_tasks']
            ),
        )

        self.logger = AppLogger(
            "app/agent/builder/supervisor/supervisor_agent",
            tool_runtime_args["project_id"],
            tool_runtime_args["chat_session_id"],
            tool_runtime_args["thread_id"],
        )
        self.file_cache = file_cache

        # State flags (reset per run)
        self.requires_build_pipeline = False
        # Task output storage (populated by _after_tool_call when generate_tasks is called)
        self.generated_tasks: List[SupervisorCoderAgentTask] = []
        self.task_summary: str = ""
        self.task_user_message: str = ""
        
    async def ainvoke(self, query: str, vector_context: str) -> SupervisorAgentResponse:
        return await self.arun(query, vector_context)

    async def arun(self, query: str, vector_context: str) -> SupervisorAgentResponse:
        """
        Run the combined supervisor agent with tool calls.

        Returns:
            SupervisorAgentResponse with user_response, task_list, task_summary, and research_result.
        """

        
        # Reset per-run state
        self.requires_build_pipeline = False
        self.generated_tasks = []
        self.task_user_message = ""

        runtime_args: ToolRuntimeArgs = self.tool_runtime_args
        project_info = extract_project_json_information(runtime_args["repo_manager"])

        thread_context = self.get_agent_memory(
            query,
            ['supervisor', 'supervisor_research', 'supervisor_task_agent', 'product_agent', 'developer_backend', 'developer_frontend']
        )
        
        formatted_presets = format_presets(STYLE_PRESETS)
        project_integrations = DatabaseOperations.get_project_integrations(
            runtime_args["project_id"], ['integration_name']
        )

        # First draft prompt should only be used before the first real completed build run.
        if not DatabaseOperations.has_completed_project_build_run(runtime_args["project_id"]):
            first_draft_prompt = load_prompt("builder/supervisor/first_draft_prompt.txt")
        else:
            first_draft_prompt = ""

        project_structure = self.tool_runtime_args["repo_manager"].get_project_structure(7)
        print("PROJECT STRUCTURE SUPERVISOR", project_structure)
        print("FIRST DRAFT PROMPT", first_draft_prompt)
        result = await self.arun_agent(
            {
                "input": f"<USER REQUEST>{query}</USER REQUEST>",
                "initial_context": vector_context,
                "agent_scratchpad": self.agent_scratchpad,
                "chat_history": thread_context,
                "accepted_integrations": ACCEPTED_INTEGRATIONS,
                "product_document": self.product_document,
                "project_setup_basic_information": project_info["basic_info"],
                "project_setup_runtime_dependencies": project_info["runtime_dependencies"],
                "project_setup_dev_dependencies": project_info["dev_dependencies"],
                "style_presets": formatted_presets,
                "integrations": project_integrations,   
                "task_limit": 5,
                "subtask_limit": 4,
                "architecture_document": self.tool_runtime_args["architecture_doc"],
                "first_draft_prompt": first_draft_prompt,
                "project_structure": project_structure
            }
        )

        # Determine response based on which exit path was taken
        if self.generated_tasks:
            # Agent called generate_tasks → build mode
            user_response = self.task_user_message
            self.logger.info(
                func_name="arun",
                msg=f"Supervisor generated {len(self.generated_tasks)} tasks"
            )
        else:
            # Agent called final_answer → no build (question/greeting)
            if result and isinstance(result, dict):
                user_response = result.get("summary", "")
            else:
                user_response = str(result) if result else "An error occurred. Please try again."
            self.logger.info(
                func_name="arun",
                msg=f"Supervisor returned final_answer (no tasks): {user_response}"
            )

        # Record memory for supervisor agent, store task summaries
        self.chat_history.extend([HumanMessage(query), AIMessage(user_response)])
        memory_content = self.task_summary if self.task_summary else user_response
        self.process_agent_memory([AIMessage(memory_content)])

        return SupervisorAgentResponse(
            user_response=user_response,
            task_list=self.generated_tasks,
            task_summary=self.task_summary,
            research_result=self.tool_call_history,
        )

    def should_stop_on_tool_result(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_out: Any,
    ) -> tuple[bool, Optional[str]]:
        """
        Custom stop condition: if check_integration finds integration doesn't exist,
        stop the agent and inform the user to set it up.
        """
        if tool_name == "check_integration" and isinstance(tool_out, dict):
            if not tool_out.get("integration_exists", False):
                return True, (
                    f"Before I can continue, you'll need to connect to "
                    f"{tool_out.get('integration_name', 'the required service')}. "
                    "Once that's done, I'll be able to proceed smoothly."
                )
        return False, None

    def _extract_stop_tool_response(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any) -> str:
        """Override to return the user_message from generate_tasks args
        instead of the generic 'Tool X completed. Response: ...' message."""
        if tool_name == "generate_tasks":
            return tool_args.get("user_message", "Generated tasks successfully.")
        return super()._extract_stop_tool_response(tool_name, tool_args, tool_out)

    def _after_tool_call(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any):
        super()._after_tool_call(tool_name, tool_args, tool_out)

        # Capture task data when generate_tasks tool is called
        if tool_name == "generate_tasks":
            raw_tasks = tool_args.get("task_list", [])
            self.generated_tasks = [
                SupervisorCoderAgentTask(**t) if isinstance(t, dict) else t
                for t in raw_tasks
            ]
            self.task_summary = tool_args.get("summary", "")
            self.task_user_message = tool_args.get("user_message", "")

        # If any non-terminal tool was called, we need the build pipeline
        if tool_name not in self.STOP_GRAPH_TOOLS and tool_name != "generate_tasks":
            self.requires_build_pipeline = True

        # generate_tasks always means build pipeline
        if tool_name == "generate_tasks":
            self.requires_build_pipeline = True

        # Cache file contents after read_file tool calls
        if tool_name == "read_file":
            file_path = tool_args.get("file_path")
            if file_path and isinstance(tool_out, str) and not tool_out.startswith("Error:"):
                if self.file_cache.set(file_path, tool_out):
                    self.logger.info(
                        func_name="_after_tool_call",
                        msg=f"[CACHE] Cached {file_path} ({len(tool_out)} bytes)"
                    )

    async def insert_full_task_list(self, task_list: List[SupervisorCoderAgentTask]) -> bool:
        """Insert the full task list and their subtasks into the agent_tasks table."""
        try:
            for task in task_list:
                parent_id = await DatabaseOperations.insert_agent_task(
                    task_type=task.type,
                    instructions=task.instructions,
                    instruction_summary=task.instruction_summary,
                    context=task.context,
                    thread_id=self.tool_runtime_args["thread_id"],
                    contract=task.contract,
                    parent_task_id=None,
                    project_id=self.tool_runtime_args["project_id"]
                )
                if task.subtasks:
                    for sub in task.subtasks:
                        await DatabaseOperations.insert_agent_task(
                            task_type=sub.type,
                            instructions=sub.instructions,
                            instruction_summary=sub.instruction_summary,
                            context=sub.context,
                            thread_id=self.tool_runtime_args["thread_id"],
                            contract=sub.contract,
                            parent_task_id=parent_id,
                            project_id=self.tool_runtime_args["project_id"]
                        )
            return True
        except Exception as e:
            self.logger.error(
                func_name="insert_full_task_list",
                msg=f"Failed to insert tasks: {e}",
            )
            return False

    @staticmethod
    def parse_task_json(task_list: List[SupervisorCoderAgentTask]):
        """Parse contract JSON schema strings into dicts for frontend streaming."""
        import json

        def parse_json_schema(schema_str: str):
            if not schema_str:
                return None
            try:
                return json.loads(schema_str)
            except json.JSONDecodeError:
                return schema_str

        try:
            for task in task_list:
                task.contract.request_schema = parse_json_schema(task.contract.request_schema)
                task.contract.response_schema = parse_json_schema(task.contract.response_schema)
                for sub in task.subtasks:
                    sub.contract.request_schema = parse_json_schema(sub.contract.request_schema)
                    sub.contract.response_schema = parse_json_schema(sub.contract.response_schema)
            return task_list
        except Exception as e:
            print(f"Error parsing task list to full json: {e}")
            return task_list
