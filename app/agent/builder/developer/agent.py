from gc import enable
import json
from typing import Any, Dict, List, Literal, Optional
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent.base_tool_agent import AgentConfig, BaseToolAgent, ToolCallHistoryObject
from app.agent.builder.developer.tools.file_system_tools import enhanced_edit_file, get_impacted_files, search_codebase
from app.agent.builder.developer.types import FileInfo
from app.agent.tools import (
    read_file,
    create_file,
    edit_file,
    delete_file,
    create_supabase_migration,
    install_dependencies_dokku,
    update_architecture,
    file_exists,
    get_seo_instructions
)

from app.agent.builder.supervisor.task_types import CoderTaskInput
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.file_cache import FileCache
from app.agent.types import AgentID
from app.util.logger import AppLogger


class DeveloperCoderAgentResponse(BaseModel):
    response: str
    completed_files: List[FileInfo]

@tool
def final_answer(summary: str) -> dict[str, str]:
    """
    Write a single cohesive paragraph (or 2 short paragraphs for complex tasks) in plain, friendly language addressed to the user. It must read naturally — not as a list of logs — but must be dense enough that a future agent reading it from memory understands exactly what was built.
    Cover every applicable area below. Skip any section that doesn't apply to this task — don't pad with "N/A":

    Files created: For each new file, name it and explain in one clause what it does and why it was needed for this task. Example: "Created src/components/ProjectCard.tsx — a reusable card component that displays project name, status badge, and last updated date, used on the dashboard grid."
    Files edited: For each modified file, name it and explain specifically what changed and why. Example: "Updated src/app/layout.tsx to wrap the app in AuthProvider so session state is accessible across all routes."
    Dependencies installed: Name each package and explain in plain terms what it enables. Example: "Installed date-fns to handle relative date formatting throughout the dashboard."
    UI, theme, and style decisions: Describe any design choices made — colors chosen, layout patterns used, component variants applied. This is especially important if this is the first UI task on the project, as these decisions become the design system baseline. Example: "Used indigo #6366f1 as the primary color with amber #f59e0b accents, Inter font, and 12px card radius — establishing a clean SaaS aesthetic."
    Backend and database changes: Describe any migrations created, tables added or modified, API routes created or changed, and what they enable. Example: "Created a migration adding the projects table with id, user_id, title, status, and created_at columns, with RLS enabled so users only see their own projects."
    Anything deferred or assumed: If something was out of scope or a pragmatic assumption was made, note it clearly so a future agent doesn't repeat or contradict it.

    Tone and length:

    Write as if explaining to the user what was just built, in plain English
    Aim for 4-8 sentences for simple tasks, up to 12 for complex ones
    Be specific about file paths, hex codes, table names — vague summaries are not useful as memory
    """
    return {"summary": summary}


class DeveloperCoderAgent(BaseToolAgent):
    def __init__(
        self, 
        model: str, 
        tool_runtime_args: ToolRuntimeArgs,
        type: Literal["Frontend", "Backend"],
        base_url: str,
        project_dependencies: List[str],
        file_cache: FileCache,
        # project_structure: str,
        shared_tool_call_history: List[ToolCallHistoryObject]=None
    ):
        self.name: AgentID = "developer_frontend" if type == 'Frontend' else 'developer_backend'
        self.prompt_path = "builder/developer/frontend_agent_prompt_v2.txt" if type == 'Frontend' else "builder/developer/backend_agent_prompt_v2.txt"
        self.project_base_url = base_url
        self.project_dependencies = project_dependencies
        self.file_cache = file_cache
        self.latest_architecture_doc = tool_runtime_args["architecture_doc"]
        
        
        # -----------------------------
        # Build tool list dynamically
        # -----------------------------
        tools = [
            read_file,
            search_codebase,
            #file_exists,
            create_file,
            edit_file,
            #enhanced_edit_file,
            delete_file,
            install_dependencies_dokku,
            update_architecture,
            get_seo_instructions,
            get_impacted_files
            #install_dependencies,
        ]

        # Only backend agents get DB migration tools
        if type == "Backend":
            tools.extend([
                create_supabase_migration,
                #edit_supabase_migration, #TODO Reevaluate if we need edit supabase migration?
            ])
        
        super().__init__(
            name=self.name,
            model=model,
            system_prompt_path=self.prompt_path,
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "base_url": lambda x: x["base_url"],
                "chat_history": lambda x: x.get("chat_history", []),
                "task_instructions": lambda x: x["task_instructions"],
                "task_context": lambda x: x["task_context"],
                "project_dependencies": lambda x: x["project_dependencies"], #Basically what AI has installed to the project. 
                "file_dependencies": lambda x: x["file_dependencies"],
                "contract": lambda x: x["contract"],
                "env_vars": lambda x: x["env_vars"],
                "agent_scratchpad": lambda x: x.get("agent_scratchpad", []),
                "architecture_doc": lambda x: x.get("architecture_doc", ""),
                "project_structure": lambda x: x.get("project_structure", ""),
                #"completed_files": lambda x: x.get("completed_files",[]),
            },
            max_iterations=15,
            tools=tools,
            final_answer_tool=final_answer,
            tool_runtime_args=tool_runtime_args,
            agent_config=AgentConfig(
                include_tool_output_history=True,
                stream_args_filter={
                    "create_file": ["file_path"],
                    "edit_file": ["file_path"],
                    "enhanced_edit_file": ["file_path"],
                    "create_supabase_migration": ["migration_name"],
                },
                exclude_stream_tool_names=['update_architecture', 'get_seo_instructions']
            ),
            enable_caching=True,
            shared_tool_call_history=shared_tool_call_history
            # testing_mode=True,
            # mock_tool_sequence=
        )
        
        self.model = model
        self.user_id = tool_runtime_args["user_id"]
        self.project_id = tool_runtime_args["project_id"]
        self.repo_id = tool_runtime_args["repo_id"]
        
        self.chat_history: list[BaseMessage] = []
        self.summaries: list[str] = []
        self.env_vars = tool_runtime_args["env_vars"]
        self.logger = AppLogger(module_name=f'app/agent/builder/{self.name}', project_id=self.project_id, chat_session_id=tool_runtime_args["chat_session_id"], thread_id=tool_runtime_args['thread_id'])
        

    async def ainvoke(self, task: CoderTaskInput) -> DeveloperCoderAgentResponse:

        try:
            self.project_structure = self.tool_runtime_args["repo_manager"].get_project_structure(7)
            print("\n========== PROJECT STRUCTURE ==========")
            print(f"Project ID: {self.tool_runtime_args['project_id']}")
            print(self.project_structure)
            print("======================================\n")
            # json_str = task.model_dump_json(indent=2)
            # self.logger.info(func_name='DeveloperCoderAgent :: ainvoke', msg="Task Input:")
            # self.logger.info(func_name='DeveloperCoderAgent :: ainvoke', msg=f"TASK JSON STRING: {json_str}")
            # self.logger.info(func_name='DeveloperCoderAgent :: ainvoke', msg=f"Completed Files Agent Invoke: {task.completed_files}")
            
            # ✅ Initialize from task input (from TaskExecutor registry)
            # Set completed files with latest list which will be input in arun agent from the executor class
            if task.completed_files:
                self.completed_files = task.completed_files

            thread_context = self.get_agent_memory(
                query=task.task_instructions,
                agent_ids=['product_agent', 'supervisor_task_agent', self.name]
            )

            print("Developer agent thread context", thread_context)
            # ✅ STEP 1: Augment file_dependencies with cached contents
            file_contents_dict = await self._get_file_contents_from_cache(task.file_dependencies)
            
            # ✅ STEP 2: Format for prompt
            file_contents_formatted = self._format_file_contents(file_contents_dict)
            
            static_input = {}
            # print("====================================")
            # print("FILE DEPENDENCIES FORMATTED", file_contents_formatted)
            # print("====================================")

            dynamic_input = {
                "input": "Please proceed with the task",
                "base_url": self.project_base_url,
                "task_instructions": task.task_instructions,
                "task_context": task.task_context,
                "chat_history": thread_context or [],
                "agent_scratchpad": self.agent_scratchpad or [],
                "project_dependencies": self.project_dependencies or [], 
                "file_dependencies": file_contents_formatted,#task.file_dependencies or [],  
                "contract": task.contract.model_dump_json(indent=2) if task.contract else {}, 
                "env_vars": self.env_vars or {},
                "architecture_document": self.tool_runtime_args["architecture_doc"],
                "project_structure": self.project_structure
                #"completed_files": self.get_completed_files_summary()
            }

            # agent_input = {
            #     "input": "Please proceed with the task",
            #     "base_url": self.project_base_url,
            #     "task_instructions": task.task_instructions,
            #     "task_context": task.task_context,
            #     "chat_history": self.chat_history or [],
            #     "agent_scratchpad": self.agent_scratchpad or [], 
            #     "project_dependencies": self.project_dependencies or [], 
            #     "file_dependencies": task.file_dependencies or [],  
            #     "contract": task.contract.model_dump_json(indent=2) if task.contract else {}, 
            #     "env_vars": self.env_vars or {},
            #     "completed_files": self.format_completed_files()
            # }
            
            #self.logger.info(func_name='ainvoke', msg=f"Agent input prepared: {list(agent_input.keys())}")
            
            #final_answer_args = await self.arun_agent(agent_input)
            final_answer_args = await self.arun_agent_auto(
                static_inputs=static_input,
                dynamic_inputs=dynamic_input,
                chat_history=self.chat_history or [],
                scratchpad=self.agent_scratchpad or []
            )
            #self.logger.info(func_name='ainvoke', msg=f"Agent completed, result: {final_answer_args}")

            summary = None
            if final_answer_args:
                summary = final_answer_args.get("summary")  # ✅ Use .get() instead of []
            else:
                summary = "No response from coder agent."
            
            #Record final answer tool summary
            self.process_agent_memory([AIMessage(summary)])

            return DeveloperCoderAgentResponse(
                response=summary,
                completed_files=self.completed_files
            )
            
        except Exception as e:
            self.logger.error(func_name='ainvoke', msg=f"Error in Coder Agent ainvoke: {str(e)}")
            import traceback
            traceback.print_exc()
            raise
    

    async def _get_file_contents_from_cache(
        self, 
        file_dependencies: List[str]
    ) -> Dict[str, str]:
        """
        Get file contents from cache. Falls back to disk read if not cached.
        
        Args:
            file_dependencies: List of file paths this task depends on
            
        Returns:
            Dictionary mapping file_path -> content for available files
        """
        file_contents = {}
        
        for file_path in file_dependencies:
            # ✅ Try cache first
            cached_content = self.file_cache.get(file_path)
            
            if cached_content:
                file_contents[file_path] = cached_content
                self.logger.info(
                    func_name="_get_file_contents_from_cache",
                    msg=f"[CACHE HIT] {file_path}"
                )
            else:
                # ✅ Cache miss - read from disk and cache it
                try:
                    content = await self._read_file_from_disk(file_path)
                    file_contents[file_path] = content
                    
                    # Add to cache for future use
                    if self.file_cache.set(file_path, content):
                        self.logger.info(
                            func_name="_get_file_contents_from_cache",
                            msg=f"[CACHED] {file_path} ({len(content)} bytes)"
                        )
                except Exception as e:
                    self.logger.error(
                        func_name="_get_file_contents_from_cache",
                        msg=f"[CACHE MISS] Could not read {file_path}: {e}"
                    )
        
        return file_contents
    
    async def _read_file_from_disk(self, file_path: str) -> str:
        """
        Read file from disk using repo_manager.
        
        Args:
            file_path: Path to file
            
        Returns:
            File content as string
        """
        repo_manager = self.tool_runtime_args["repo_manager"]
        return repo_manager.read_file(file_path)
    
    def get_latest_architecture_doc(self) -> str | None:
        return getattr(self, 'latest_architecture_doc', None)

    def _format_file_contents(self, file_contents: Dict[str, str]) -> str:
        """
        Format file contents for inclusion in prompt.
        
        Args:
            file_contents: Dictionary of file_path -> content
            
        Returns:
            Formatted string for prompt
        """
        if not file_contents:
            return "(No file contents available. Use search_codebase tool if you need file contents.)"
        
        parts = []
        for file_path, content in file_contents.items():
            # Truncate very large files
            if len(content) > 15000:  # 15K chars
                content = content[:15000] + "\n\n... (file truncated, use read_file tool for full content)"
            
            parts.append(
                f"### File: {file_path}\n"
                f"```\n{content}\n```"
            )
        
        return "\n\n".join(parts)

    
    def _after_tool_call(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any):
        """Track completed files after tool execution."""
        super()._after_tool_call(tool_name, tool_args, tool_out)
        
        # ✅ Check if this is a file operation tool
        if tool_name in ['create_file', 'edit_file', 'enhanced_edit_file', 'create_supabase_migration']:

        
            # ✅ Extract file_path based on tool type
            if tool_name == 'create_supabase_migration':
                file_path = tool_args.get('migration_name')
            else:
                file_path = tool_args.get('file_path')
            
            # Safety check
            if not file_path:
                self.logger.error(
                    func_name="_after_tool_call",
                    msg=f"⚠️  {tool_name} called but no file path found in  for after tool call hook"
                )
                return
            
            # Extract metadata
            file_purpose = tool_args.get('purpose', 'No purpose provided')
            
            # Create FileInfo object
            file_obj = FileInfo(path=file_path, purpose=file_purpose)
            
            # Add to tracking
            self.add_completed_file(file_obj)

         # Extract architecture doc update
        if tool_name == 'update_architecture':
            updated_doc = tool_out.get("architecture_doc") if isinstance(tool_out, dict) else None
            if updated_doc:
                self.latest_architecture_doc = updated_doc  # store on agent instance

        
    # def format_completed_files(self) -> str:
    #     """
    #     Format completed files in LLM readable format
    #     """
    #     lines = []
    #     # Section 2: Completed Files
    #     if self.completed_files:
    #         for idx, file in enumerate(self.completed_files, 1):
    #             lines.append(f"{idx}. {file.path}")
    #             lines.append(f"   └─ Purpose: {file.purpose}")
    #     else:
    #         lines.append("(No completed files yet)")
        
    #     print("Formatted Tool Call Summary: ", "\n".join(lines))
    #     return "\n".join(lines)