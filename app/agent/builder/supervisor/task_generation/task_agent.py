import json
from typing import Any, List, Optional
from uuid import uuid4

from langchain.schema import AIMessage
from pydantic import BaseModel, ConfigDict


from app.agent.base_structured_agent import BaseStructuredOutAgent

from app.agent.builder.supervisor.task_types import SupervisorCoderAgentTask, SupervisorCoderAgentTaskJson
from app.agent.builder.utils_formatting import get_clean_schema 
from app.agent.constants import STYLE_PRESETS
 

from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import extract_project_json_information
from app.agent.types import AgentBaseArgs
from app.agent.utils import format_presets
from app.database.operations import DatabaseOperations
from app.memory.code.chat_memory.chat_memory import get_chat_context_with_fallback
from app.services.github.repo_manager import RepoManager
from app.util.llm_event_streamer import StreamEvent
from app.util.logger import AppLogger



class TaskAgentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str
    task_list: List[SupervisorCoderAgentTask]
 

class TaskAgent(BaseStructuredOutAgent):
    
    def __init__(
        self,
        model: str,
        agent_args: AgentBaseArgs,
        repo_manager: RepoManager,
        product_document: str | None = None,
    ):
        self.product_document = product_document
        self.repo_manager = repo_manager
        super().__init__(
            name="supervisor_task_agent",
            model=model,
            system_prompt_path="builder/supervisor/task_generation/task_prompt.txt",
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "chat_history": lambda x: x.get("chat_history", []),
                "research_context": lambda x: x.get("research_context", []),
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
                "task_structure": lambda x: x.get("task_structure"),
                "integrations": lambda x: x["integrations"],
                "task_limit": lambda x: x["task_limit"],
                "subtask_limit": lambda x: x["subtask_limit"],
            },
            agent_args=agent_args,
            output_structure=TaskAgentResponse,
            logger=AppLogger("app/agent/builder/supervisor/task_generation/task_agent", agent_args["project_id"], agent_args["chat_session_id"], agent_args["thread_id"]),
            timeout=600.0,
        )
        

    async def ainvoke(self, research_context: str, original_prompt: str) -> TaskAgentResponse:
        return await self.arun(research_context, original_prompt)

    async def arun(self, research_context: str, original_prompt: str) -> TaskAgentResponse:
        """
        :Description: 
            Runs the task agent to generate a list of structured tasks for input to coder agent. 
        
        :Args:
            research_context -> Research tool outputs from research agent 
        
        :Returns:
            user_response - Essentially like final answer, returns response to be sent to user 
            research_results - Agent scratch pad which holds all the tool call outputs of research into what context is needed for task generation. 
        """
       
        project_info = extract_project_json_information(self.repo_manager)

        
        formatted_presets = format_presets(STYLE_PRESETS)
        schema_clean = get_clean_schema(SupervisorCoderAgentTask)
        
        # When preparing your research context:
        #research_context_safe = self.escape_template_brackets(research_context)
        #self.logger.info(func_name="[Task Agent] :: arun", msg=f"RESEARCH CONTEXT SAFE FROM RESEARCH AGENT {research_context_safe}")

        thread_context = self.get_agent_memory(
            original_prompt,
            ['supervisor_task_agent', 'product_agent', 'supervisor_research', 'developer_backend']
        )
        
        print("TASK AGENT THREAD CONTEXT", thread_context)
        
        project_integrations = DatabaseOperations.get_project_integrations(self.agent_args["project_id"], ['integration_name'])

        # VERIFY THE SCHEMA
        schema = SupervisorCoderAgentTask.model_json_schema()
        # print("MODEL JSON SCHEMA TASK AGENT",json.dumps(schema, indent=2))

        task_response:TaskAgentResponse = await self.arun_agent(
            {
                "input": f"<USER REQUEST>{original_prompt}</ USER REQUEST>",
                "research_context": research_context,
                "chat_history": thread_context,
                "style_presets": formatted_presets,
                "product_document": self.product_document,
                "project_setup_basic_information": project_info["basic_info"],
                "project_setup_runtime_dependencies": project_info[
                    "runtime_dependencies"
                ],
                "project_setup_dev_dependencies": project_info["dev_dependencies"],
                "task_structure": schema_clean,
                "integrations": project_integrations,
                "task_limit": 5,
                "subtask_limit": 4,
            }
        )

        print("TASK AGENT RESPONSE SUMMARY", task_response.summary)
        self.process_agent_memory(
            [AIMessage(task_response.summary)]
        )
        
        # self.logger.info(func_name="arun", msg=f"Exited task agent flow, returned with task list: {task_response}")
        # self.logger.info(func_name="arun", msg=f"type(task_list) = {type(task_response)}")

        # Return the outputs of the tool 
        return TaskAgentResponse(
            task_list=task_response.task_list,
            summary=task_response.summary
        )

    async def insert_full_task_list(self, task_list: List[SupervisorCoderAgentTask]) -> bool:
        """
        Inserts the full task list and their subtasks into the agent_tasks table.
        """
        

        # for i, task in enumerate(task_list):
        #     print(f"\n--- TASK {i} ---")
        #     print(task.model_dump_json(indent=2))

        try:
            for task in task_list:
                # Insert main task
                parent_id = await DatabaseOperations.insert_agent_task(
                    task_type=task.type,
                    instructions=task.instructions,
                    instruction_summary=task.instruction_summary,
                    context=task.context,
                    thread_id=self.agent_args["thread_id"],
                    contract=task.contract,
                    parent_task_id=None
                )

                # Insert subtasks (if any)
                if task.subtasks:
                    for sub in task.subtasks:
                        await DatabaseOperations.insert_agent_task(
                            task_type=sub.type,
                            instructions=sub.instructions,
                            instruction_summary=sub.instruction_summary,
                            context=sub.context,
                            thread_id=self.agent_args["thread_id"],
                            contract=sub.contract,
                            parent_task_id=parent_id  # link to parent
                        )
            return True
        except Exception as e:
            self.logger.error(
                func_name="insert_full_task_list",
                msg=f"Failed to insert tasks: {e}"
            )
            return False

    def parse_task_json(self, task_list: List[SupervisorCoderAgentTask]) -> SupervisorCoderAgentTaskJson:
        def parse_json_schema(schema_str: str) -> dict[str, Any] | None:
            if not schema_str:
                return None  # empty string means "no contract"
            try:
                return json.loads(schema_str)
            except json.JSONDecodeError as e:
                raise ValueError(f"Invalid JSON schema: {e}")

        try:
            for task in task_list:
                contract = task.contract

                contract.request_schema = parse_json_schema(contract.request_schema)
                contract.response_schema = parse_json_schema(contract.response_schema)
            return task_list
        except Exception as e:
            print("Error parsing task list to full json",e)
