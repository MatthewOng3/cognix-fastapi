import asyncio
from dataclasses import dataclass
from enum import Enum
import json
from typing import Any, Dict, List, Optional

from langchain.schema import AIMessage, BaseMessage
from langchain_core.messages import ToolCall, ToolMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, Tool
from pydantic import BaseModel
from app.agent.builder.developer.types import CoderCompletedFile, FileInfo
from app.agent.builder.config import MODEL_CONFIG
from app.agent.builder.utils_formatting import escape_template_brackets, indent_multiline
from app.agent.developer.tools.utils import ToolRuntimeArgs, run_async_from_sync
from app.agent.types import AgentID
from app.agent.utils import load_prompt
from app.credits.credit_management import CreditManagement
from app.llms.get_llm import get_openrouter_llm

from app.llms.prompt_caching import CachedPromptBuilder
from app.services.mem0.mem0_add_memory import add_agent_messages_memory
from app.services.mem0.mem0_memory_retrieval import search_project_memories
from app.util.logger import AppLogger
from app.util.types.openrouter import UsageMetadata


class StopSignal(Enum):
    """Signals for controlling agent flow"""
    CONTINUE = "continue"
    STOP_WITH_MESSAGE = "stop_with_message"
    STOP_WITH_FINAL_ANSWER = "stop_with_final_answer"


@dataclass
class ToolExecutionResult:
    """Result of a tool execution with control flow information"""
    tool_message: ToolMessage
    success: bool
    stop_signal: StopSignal = StopSignal.CONTINUE
    final_answer_override: Optional[str] = None
    #response_override: Optional[str] = None

class ToolCallHistoryObject(BaseModel):
    """Track custom tool call history with tool result"""
    tool_name: str
    tool_args: dict[str, Any]
    tool_success: bool
    tool_output: Optional[str] = None

@dataclass
class AgentConfig:
    """Configuration for agent behavior"""
    priority_tool_names: list[str] = None
    stop_tool_names: list[str] = None
    enforce_final_answer_after_user_input: bool = True
    include_tool_output_history: bool = False
    # Maps tool names to the list of arg keys to include in streamed events.
    # Tools not listed stream all args. e.g. {"create_file": ["file_path"]}
    stream_args_filter: Optional[dict[str, list[str]]] = None
    # Tools that should NOT emit stream events to the frontend
    exclude_stream_tool_names: list[str] = None

    def __post_init__(self):
        self.priority_tool_names = self.priority_tool_names or []
        self.stop_tool_names = self.stop_tool_names or []
        self.exclude_stream_tool_names = self.exclude_stream_tool_names or []

@dataclass
class TestModeConfig:
    """Configuration for testing mode"""
    enabled: bool = False
    mock_tool_sequence: Optional[List[List[dict]]] = None
    mock_tool_outputs: Optional[dict[str, Any]] = None
    
    def __post_init__(self):
        if self.enabled and not self.mock_tool_sequence:
            raise ValueError("mock_tool_sequence is required when testing mode is enabled")

class BaseToolAgent:
    def __init__(
        self,
        name: str,
        model: str,
        system_prompt_path: str,
        input_mapping_pipeline: dict[str, Any],
        max_iterations: int,
        tools: list[BaseTool],
        final_answer_tool: BaseTool,
        tool_runtime_args: ToolRuntimeArgs,
        tool_calls_to_exclude_history: Optional[List[str]] = None,
        agent_config: Optional[AgentConfig] = None,
        enable_caching: bool = False,
        #Testing mode parameters
        testing_mode: bool = False,
        mock_tool_sequence: Optional[List[List[dict]]] = None,
        mock_tool_outputs: Optional[dict[str, Any]] = None,
        # Initial tool call history to start with (from shared state)
        # Agent will initialize its local history from this, then updates go back to shared state
        shared_tool_call_history: Optional[List[ToolCallHistoryObject]] = None,
    ):
        """
        Initialize BaseToolAgent with optional testing mode.
        
        Args:
            ... (existing args)
            shared_tool_call_history: Initial tool call history to start with (from executor's shared state).
            Agent initializes its local history from this. After agent completes, executor merges
            agent's local history back into shared state.
        """
        self.name = name
        self.model = model
        self.model_config = MODEL_CONFIG[model]
        self.max_iterations = max_iterations
        self.streamer = tool_runtime_args["streamer"]

        #Set tools
        self.tools = tools
        # ✅ FIX: Provide default empty list instead of None
        self.exclude_from_tool_call_history = tool_calls_to_exclude_history or []
        # ✅ Initialize tool call history from shared state (if provided)
        # This allows agents to start with the latest shared history
        initial_history = shared_tool_call_history if shared_tool_call_history is not None else []
        self.tool_call_history: List[ToolCallHistoryObject] = initial_history.copy() if initial_history else []
        self.final_answer_tool = final_answer_tool
        self.name2tool = {tool.name: tool for tool in self.tools + [final_answer_tool]}
        self.tool_runtime_args = tool_runtime_args
        #Mainly for developer agent
        self.completed_files = []
        
        self.count = 0
        self.last_tool_called = None  # Track last tool to prevent infinite loops

        # Agent configuration for specific parameters
        self.config = agent_config or AgentConfig()
        
        # Testing mode setup
        self.test_mode_config = TestModeConfig(
            enabled=testing_mode,
            mock_tool_sequence=mock_tool_sequence,
            mock_tool_outputs=mock_tool_outputs or {}
        )

        # ==== Caching set up ====
        #Check if caching is supported by model AND explicitly enabled
        self.caching_enabled = getattr(self.model_config, 'caching', False) and enable_caching and not testing_mode
        
        # Load static prompt
        self.static_prompt = load_prompt(system_prompt_path)
        # ✅ Initialize cache builder
        if self.caching_enabled:
            self.cache_builder = CachedPromptBuilder(
                static_system_prompt=self.static_prompt,
                enable_caching=True,
                cache_ttl="1h" if name in ["developer_frontend", "developer_backend"] else None,
                max_breakpoints=4
            )

        #For non cached agents
        self.llm = get_openrouter_llm(self.model)
        self.prompt = ChatPromptTemplate.from_messages(
            [
                ("system", load_prompt(system_prompt_path)),
                MessagesPlaceholder(variable_name="chat_history", optional=True),
                ("human", "{input}"),
                MessagesPlaceholder(variable_name="agent_scratchpad", optional=True),
            ],
        )

        # Initialize LLM (real or mock based on testing_mode)
        if testing_mode:
            from app.agent.agent_testing.mock_llm import MockToolCall, MockLLM
            
            # Convert dict format to MockToolCall objects
            converted_sequence = []
            for iteration_calls in mock_tool_sequence:
                iteration = []
                for call_dict in iteration_calls:
                    iteration.append(MockToolCall(
                        tool_name=call_dict["name"],
                        args=call_dict["args"],
                        call_id=call_dict.get("id")
                    ))
                converted_sequence.append(iteration)
            
            self.llm = MockLLM(converted_sequence)
            print(f"[{self.name}] ⚠️  TESTING MODE ENABLED - Using Mock LLM (no credits will be consumed)")
        else:
            self.llm = get_openrouter_llm(self.model)
        
        self.prompt = ChatPromptTemplate.from_messages(
            [
                ("system", load_prompt(system_prompt_path)),
                MessagesPlaceholder(variable_name="chat_history", optional=True),
                ("human", "{input}"),
                MessagesPlaceholder(variable_name="agent_scratchpad", optional=True),
            ],
        )

        self.logger = AppLogger("app/agent/tool_only_agent", tool_runtime_args["project_id"], tool_runtime_args["chat_session_id"], tool_runtime_args["thread_id"])
        self.agent_scratchpad = []
        #
        self.completed_files: List[FileInfo] = []
        #self.logger.info(func_name="BaseToolAgent Init", msg="BaseToolAgent Initialized")
         # ✅ Log caching status
        if self.caching_enabled:
            ttl = self.cache_builder.cache_ttl or '5min'
            self.logger.info(
                func_name="__init__",
                msg=f"[{self.name}] Prompt caching ENABLED (TTL: {ttl})"
            )
        # Build the agent chain with optional structured output
        self.build_agent_chain(input_mapping_pipeline)
         

    def build_agent_chain(self, input_mapping_pipeline: dict[str, Any]):
        """
        :Description:
            Build the agent chain
        """
        # ✅ Add tool_call_summary to the pipeline automatically
        enhanced_pipeline = input_mapping_pipeline.copy()
        enhanced_pipeline["tool_call_summary"] = lambda x: self._format_tool_call_summary()
        enhanced_pipeline["iteration_progress"] = lambda x: self._format_iteration_progress()
    
        # Build agent with enhanced pipeline
        self.agent = enhanced_pipeline | self.prompt | self.llm.bind_tools(
            self.tools + [self.final_answer_tool],
            tool_choice="any"
        )

        # Final compiled agent
        # self.agent = input_mapping_pipeline | self.prompt | self.llm.bind_tools(
        #     self.tools + [self.final_answer_tool],
        #     tool_choice="any"
        # )
    
    
    def _get_mock_tool_output(self, tool_name: str) -> Optional[str]:
        """Get mock tool output if in testing mode and override is specified"""
        if self.test_mode_config.enabled and tool_name in self.test_mode_config.mock_tool_outputs:
            return self.test_mode_config.mock_tool_outputs[tool_name]
        return None

    def is_priority_tool(self, tool_name: str) -> bool:
        """Check if a tool should be executed with priority"""
        return tool_name in self.config.priority_tool_names

    def is_stop_tool(self, tool_name: str) -> bool:
        """Check if a tool should stop agent execution"""
        return tool_name in self.config.stop_tool_names

    def _get_filtered_stream_args(self, tool_name: str, tool_args: dict) -> dict:
        """Filter tool args for streaming based on stream_args_filter config.
        Returns only the allowed keys if the tool has a filter, otherwise returns all args."""
        if not self.config.stream_args_filter or tool_name not in self.config.stream_args_filter:
            return tool_args
        allowed_keys = self.config.stream_args_filter[tool_name]
        return {k: v for k, v in tool_args.items() if k in allowed_keys}

    def get_tool_call_history(self) -> List[ToolCallHistoryObject]:
        return self.tool_call_history
    

    def should_stop_on_tool_result(
        self, 
        tool_name: str, 
        tool_args: dict[str, Any], 
        tool_out: Any
    ) -> tuple[bool, Optional[str]]:
        """
        Hook for child classes to define custom stop conditions.
        For example for check integration tool, you would check the integration_exists field if True, then 
        return should stop and the final answer 
        Returns:
            tuple: (should_stop, final_answer_args_override)
        """
        return False, None

    def handle_tool_execution_error(
        self, 
        tool_name: str, 
        tool_args: dict[str, Any], 
        error: Exception
    ) -> str:
        """
        Hook for child classes to customize error handling.
        
        Returns:
            str: Error message to include in tool response
        """
        return f"Error: Unable to execute tool - {error}"

    def create_tool_message(
        self,
        tool_id: str,
        tool_name: str,
        tool_out: Any,
        custom_content: Optional[str] = None
    ) -> ToolMessage:
        """
        Hook to customize tool message formatting.
        
        Args:
            tool_id: The tool call ID
            tool_name: The tool name
            tool_out: The tool output
            custom_content: Optional custom message content
            
        Returns:
            ToolMessage: Formatted tool message
        """
        if custom_content:
            return ToolMessage(content=custom_content, tool_call_id=tool_id)
        
        response = (
            f"""
            <tool_name>
                Tool name: {tool_name}
            </tool_name>

            <tool_result>
                {tool_out}
            </tool_result>
            """
        ).strip()

        return ToolMessage(content=response, tool_call_id=tool_id)

    def validate_tool_sequence(self, current_tool_names: list[str]) -> tuple[bool, Optional[dict[str, Any]]]:
        """
        Validate tool call sequences to prevent infinite loops.
        
        Returns:
            tuple: (is_invalid, final_answer_override)
        """
        if not self.config.prevent_consecutive_same_tool:
            return False, None
            
        # Check for consecutive same tool calls
        if len(current_tool_names) == 1:
            current_tool = current_tool_names[0]
            if current_tool == self.last_tool_called and current_tool not in self.config.priority_tool_names:
                return True, {
                    "summary": (
                        f"Agent error: Attempted to call {current_tool} twice in a row without taking action. "
                        "This violates the agent's operation protocol. Please try rephrasing your request."
                    )
                }
        
        # Check for user input without follow-up
        if (self.config.enforce_final_answer_after_user_input and 
            self.last_tool_called == "request_user_input" and 
            self.final_answer_tool.name not in current_tool_names):
            return True, {
                "summary": (
                    "I need your input to proceed. Please provide the requested information and I'll continue."
                )
            }
        
        return False, None

    def record_tool_history(self, tool_name: str, tool_args: dict[str, Any], tool_output: str, tool_success: bool):
        """Record tool call in local history (will be merged back to shared state by executor)."""
        if tool_name not in self.exclude_from_tool_call_history:
            tool_call_obj = ToolCallHistoryObject(
                tool_name=tool_name, 
                tool_args=tool_args, 
                tool_success=tool_success,
                tool_output=tool_output
            )
            # Add to local history (which started as a copy of shared state)
            # Check if already exists to avoid duplicates within this agent's execution
            if not self._is_duplicate_tool_call(tool_name, tool_args, self.tool_call_history):
                self.tool_call_history.append(tool_call_obj)
    
    def _is_duplicate_tool_call(
        self, 
        tool_name: str, 
        tool_args: dict[str, Any], 
        history: List[ToolCallHistoryObject]
    ) -> bool:
        """
        Check if a tool call with the same name and arguments already exists in history.
        
        Args:
            tool_name: Name of the tool
            tool_args: Arguments passed to the tool
            history: List of tool call history objects to check against
            
        Returns:
            True if duplicate found, False otherwise
        """
        normalized_new_args = self._normalize_args(tool_args)
        for existing_call in history:
            if existing_call.tool_name == tool_name:
                # Compare arguments - normalize dicts for comparison
                normalized_existing_args = self._normalize_args(existing_call.tool_args)
                if normalized_new_args == normalized_existing_args:
                    return True
        return False
    
    def _normalize_args(self, args: dict[str, Any]) -> str:
        """
        Normalize tool arguments for comparison (handles dict ordering, etc.).
        Converts to JSON string for consistent comparison.
        
        Args:
            args: Tool arguments dict
            
        Returns:
            JSON string representation (normalized)
        """
        # Convert to JSON string with sorted keys for consistent comparison
        # This handles nested dicts, list ordering, and ensures consistent comparison
        try:
            return json.dumps(args, sort_keys=True)
        except (TypeError, ValueError):
            # Fallback: convert to string if JSON serialization fails
            return str(args)

    def _sanitize_tool_args_for_prompt(self, tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
        """
        Remove large file payloads from prompt-visible tool history while keeping
        enough metadata for the model to avoid duplicate tool calls.

        This only affects prompt formatting, not duplicate detection or actual
        stored runtime state.
        """
        sanitized_args = dict(tool_args)

        if tool_name == "create_file":
            content = sanitized_args.get("content")
            if isinstance(content, str):
                sanitized_args["content"] = f"<omitted: {len(content)} chars>"

        if tool_name == "edit_file":
            old_str = sanitized_args.get("old_str")
            new_str = sanitized_args.get("new_str")
            if isinstance(old_str, str):
                sanitized_args["old_str"] = f"<omitted: {len(old_str)} chars>"
            if isinstance(new_str, str):
                sanitized_args["new_str"] = f"<omitted: {len(new_str)} chars>"

        return sanitized_args

    def execute_tool(self, tool_call: ToolCall):
        """Sync wrapper around async execute_tool implementation."""
        return run_async_from_sync(self.aexecute_tool, tool_call)
    
    async def aexecute_tool(self, tool_call: ToolCall) -> ToolExecutionResult:
        tool_id = tool_call["id"]
        tool_name = "unknown"
        tool_args: dict[str, Any] = {}
        tool_out: Any = None
        stop_signal = StopSignal.CONTINUE
        final_answer_override: Optional[str] = None
        tool_success = True
        #custom_message: Optional[str] = None

        try:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            
            # ✅ Check for duplicate tool calls in local history (skip final_answer)
            # Local history includes all previous calls from shared state + this agent's calls
            # if tool_name != self.final_answer_tool.name and self.tool_call_history:
            #     if self._is_duplicate_tool_call(tool_name, tool_args, self.tool_call_history):
            #         # Find the original successful call
            #         original_call = None
            #         normalized_new_args = self._normalize_args(tool_args)
            #         for existing_call in self.tool_call_history:
            #             if (existing_call.tool_name == tool_name and 
            #                 self._normalize_args(existing_call.tool_args) == normalized_new_args):
            #                 original_call = existing_call
            #                 break
                    
            #         # Return cached result without executing
            #         duplicate_message = (
            #             f"This tool call was already executed successfully. "
            #             f"Tool: {tool_name}, Args: {json.dumps(tool_args, indent=2)}. "
            #             f"Original result: {original_call.tool_output if original_call and original_call.tool_output else 'N/A'}"
            #         )
                    
            #         self.logger.info(
            #             func_name="aexecute_tool",
            #             msg=f"[{self.name.upper()}] ⚠️  DUPLICATE DETECTED: {tool_name} - Skipping execution"
            #         )
                    
            #         tool_out = duplicate_message
            #         tool_success = True  # Consider it successful since it was already done
                    
            #         # Create tool message and return early
            #         tool_message = self.create_tool_message(tool_id, tool_name, tool_out)
            #         # Don't record duplicate in history (it's already there)
                    
            #         return ToolExecutionResult(
            #             tool_message=tool_message,
            #             stop_signal=stop_signal,
            #             success=tool_success,
            #             final_answer_override=final_answer_override,
            #         )
            
            #print(f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name}")
            
            self.logger.info(
                func_name="aexecute_tool",
                msg=f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name}"
            )

            if tool_name == "install_dependencies":
                print("Tool args:", tool_args)
            #\n Tool Args: {json.dumps(tool_args, indent=2)
            
            config: RunnableConfig = {"configurable": self.tool_runtime_args}
            tool: Tool = (
                self.final_answer_tool
                if tool_name == self.final_answer_tool.name
                else self.name2tool[tool_name]
            )

             #✅ ONLY stream tool_call_start if NOT final_answer and NOT excluded
            should_stream = (
                tool_name != self.final_answer_tool.name
                and tool_name not in self.config.exclude_stream_tool_names
            )
            if should_stream:
                self.streamer.emit_stream_event(
                    "tool_call_start",
                    {
                        "tool_id": tool_id,
                        "tool_name": tool_name,
                        "tool_args": self._get_filtered_stream_args(tool_name, tool_args),
                    },
                )

                # ✅ ADD THIS: Give event loop time to process the queue
                await asyncio.sleep(0.1)  # 100ms delay to flush the event

            # Check for mock output override
            mock_output = self._get_mock_tool_output(tool_name)
            if mock_output is not None:
                tool_out = mock_output
                print(f"[{self.name.upper()}] 🧪 Using mock output for {tool_name}")
            else:
                # Execute tool normally
                if tool.coroutine:
                    tool_out = await tool.ainvoke(tool_args, config)
                else:
                    tool_out = tool.invoke(tool_args, config)


            # Check if this is always a stop tool, like requesting user input
            if self.is_stop_tool(tool_name):
                stop_signal = StopSignal.STOP_WITH_FINAL_ANSWER
                final_answer_override = self._extract_stop_tool_response(tool_name, tool_args, tool_out)
            
            # Check custom stop conditions (hook for child classes), so child classes define the stop condition
            # For example when triggering an integration
            should_stop, custom_override = self.should_stop_on_tool_result(
                tool_name, tool_args, tool_out
            )
            
            if should_stop:
                stop_signal = StopSignal.STOP_WITH_FINAL_ANSWER
                final_answer_override = custom_override or final_answer_override

        except Exception as e:
            self.logger.error(
                func_name="aexecute_tool",
                msg=f"[{self.name}] Error (execute_tool): {e}"
            )
            tool_out = self.handle_tool_execution_error(tool_name, tool_args, e)
            tool_success = False

        # ✅ ONLY stream tool_call_complete if NOT final_answer and NOT excluded
        if should_stream:
            self.streamer.emit_stream_event(
                "tool_call_complete",
                {"tool_id": tool_id},
            )
    
        
        self.logger.info(
            func_name="aexecute_tool",
            msg=f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name} :: Tool Call Completed"
        )

        # Create tool message
        tool_message = self.create_tool_message(tool_id, tool_name, tool_out)

        #print(f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name}")
        # print(tool_out)

        #Record tool call history, TODO Add this to database would be good
        self.record_tool_history(tool_name, tool_args, tool_message.content, tool_success)
        
        # Post-execution hook
        self._after_tool_call(tool_name, tool_args, tool_out)

        return ToolExecutionResult(
            tool_message=tool_message,
            stop_signal=stop_signal,
            success=tool_success,
            #response_override=
            final_answer_override=final_answer_override,
            # custom_message=custom_message
        )

    def _extract_stop_tool_response(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
        tool_out: Any
    ) -> str:
        """
        Extract final answer from stop tool output.
        Child classes can override this to customize the extraction logic.
        """
        return f"Tool {tool_name} completed. Response: {tool_out}"

    def run_agent(self, agent_input: dict[str, Any]) -> dict[str, Any] | None:
        """Sync wrapper around async run_agent implementation."""
        return run_async_from_sync(self.arun_agent, agent_input)

    def add_completed_file(self, file_obj: FileInfo):
        """
        Centralized method to track completed files.
        Prevents duplicates and provides logging.
        """
        # if file_path in self.completed_files:
        #     self.logger.error(
        #         func_name="add_completed_file",
        #         msg=f"⚠️  File {file_path} already tracked - overwriting"
        #     )
        
        self.completed_files.append(file_obj)
        print(f"✅ Tracked: {file_obj.model_dump_json(indent=2)} (Total: {len(self.completed_files)})")
    
    def get_completed_files_summary(self) -> List[FileInfo]:
        """
        Format completed files for prompt injection.
        Returns list of {path, purpose} dicts.
        """
        lines = []
        # Section 2: Completed Files
        if self.completed_files:
            for idx, file in enumerate(self.completed_files, 1):
                lines.append(f"{idx}. {file.path}")
                lines.append(f"   └─ Purpose: {file.purpose}")
        else:
            lines.append("(No completed files yet)")
        
        #print("Formatted Tool Call Summary: ", "\n".join(lines))
        return "\n".join(lines)

    async def arun_agent_auto(
        self,
        static_inputs: Dict[str, Any],
        dynamic_inputs: Dict[str, Any],
        chat_history: Optional[List[BaseMessage]] = None,
        scratchpad: Optional[List[Any]] = None
    ) -> dict[str, Any] | None:
        """
        Smart method - automatically uses cached version if caching is enabled,
        otherwise falls back to traditional method.
        
        Args:
            static_inputs: Static/semi-static inputs to cache
                Example: {"base_url": "...", "project_dependencies": [...]}
            dynamic_inputs: Inputs that change every request/iteration
                Example: {"task_instructions": "...", "completed_files": "..."}
            chat_history: Previous conversation messages
            scratchpad: Agent's internal state
            
        Returns:
            Dict with "summary" key containing final answer
        """
        print("[ARUN_AGENT_AUTO]", self.caching_enabled, self.model_config)
        # ✅ If caching not supported/enabled, combine inputs and use old method
        if not self.caching_enabled:
            combined_inputs = {**static_inputs, **dynamic_inputs}
            if chat_history:
                combined_inputs["chat_history"] = chat_history
            if scratchpad:
                combined_inputs["agent_scratchpad"] = scratchpad
            
            self.logger.info(
                func_name="arun_agent_auto",
                msg=f"[{self.name}] Using traditional method (caching: {'not supported' if not getattr(self.model_config, 'cache', False) else 'disabled'})"
            )
            return await self.arun_agent(combined_inputs)
        
        # ✅ Use cached method
        self.logger.info(
            func_name="arun_agent_auto",
            msg=f"[{self.name}] Using cached method"
        )

        return await self.arun_agent_cached(
            static_inputs=static_inputs,
            dynamic_inputs=dynamic_inputs,
            chat_history=chat_history,
            scratchpad=scratchpad
        )
        
    async def arun_agent(self, agent_input: dict[str, Any]) -> dict[str, Any] | None:
        self.count = 0
        self.last_tool_called = None
        self.agent_scratchpad.clear()

        agent_response: str | None = None
        
        # ✅ NEW: Log testing mode status
        if self.test_mode_config.enabled:
            print(f"[{self.name.upper()}] 🧪 Running in TESTING MODE")
            print(f"[{self.name.upper()}] 🧪 Mock sequence has {len(self.test_mode_config.mock_tool_sequence)} iterations")

        while self.count < self.max_iterations:
            self.count += 1
            
            # ✅ NEW: Update completed_files in agent_input before each iteration
            # ✅ Update agent_input with current state
            agent_input["completed_files"] = self.get_completed_files_summary()
            # tool_history = self._format_tool_call_summary()
            # agent_input["tool_call_summary"] = tool_history
 
            # Invoke agent to generate tool calls
            response = await self.agent.ainvoke(agent_input)
            tool_calls = response.tool_calls
            print("=====================================")
            print(f"Agent Tool Calls for iteration: {self.count}")
            [print(tool_call["name"]) for tool_call in tool_calls]
            print("=====================================")
            
            # Log response (excluding coder for now)
            if self.name not in ['developer_frontend', 'developer_backend']:
                # safe_response = str(response).replace("{", "(").replace("}", ")")
                self.logger.info(
                    func_name="arun_agent",
                    msg=f"[{self.name}]--Response :: {response}"
                )

            if not self.test_mode_config.enabled:
                # Record usage
                usage_metadata: UsageMetadata = response.usage_metadata
                CreditManagement.log_llm_usage(
                    user_id=self.tool_runtime_args["user_id"],
                    project_id=self.tool_runtime_args["project_id"],
                    conversation_id=self.tool_runtime_args["thread_id"],
                    call_id=response.id,
                    model_config=self.model_config,
                    input_tokens=usage_metadata["input_tokens"],
                    output_tokens=usage_metadata["output_tokens"]
                )

            # Separate priority and regular tools
            priority_tools = []
            other_tools = []

            for tool_call in tool_calls:
                if self.is_priority_tool(tool_call["name"]):
                    priority_tools.append(tool_call)
                else:
                    other_tools.append(tool_call)

            tool_obs = []
            should_stop = False

            # Execute priority tools sequentially
            for tool_call in priority_tools:
                result = await self.aexecute_tool(tool_call)
                tool_obs.append(result.tool_message)
                
                if result.stop_signal != StopSignal.CONTINUE:
                    agent_response = result.final_answer_override
                    should_stop = True
                    break

            if should_stop:
                self.agent_scratchpad.extend([response] + tool_obs)
                break

            # Execute other tools in parallel
            if other_tools:
                other_results = await asyncio.gather(
                    *[self.aexecute_tool(tc) for tc in other_tools]
                )
                
                for result in other_results:
                    tool_obs.append(result.tool_message)
                    
                    if result.stop_signal != StopSignal.CONTINUE:
                        agent_response = result.final_answer_override
                        should_stop = True
                        break

            # Append to scratchpad
            self.agent_scratchpad.extend([response] + tool_obs)

            if should_stop:
                break

            # Validate tool sequence
            current_tool_names = [tc["name"] for tc in tool_calls]
            #TODO Modify this 
            # is_invalid, override = self.validate_tool_sequence(current_tool_names)
            
            # if is_invalid:
            #     print(f"[{self.name.upper()}] ERROR: Invalid tool sequence detected")
            #     final_answer_args = override
            #     break

            # Update last tool called
            for tool_name in current_tool_names:
                if tool_name != self.final_answer_tool.name:
                    self.last_tool_called = tool_name
                    break

            # Check for final answer
            found_final_answer = False
            for tool_call in tool_calls:
                if tool_call["name"] == self.final_answer_tool.name:
                    agent_response = tool_call["args"]
                    agent_response = agent_response["summary"]
                    found_final_answer = True
                    break

            if found_final_answer:
                break

        # Handle max iterations
        if agent_response is None:
            print(f"[{self.name.upper()}] ERROR: Max iterations ({self.max_iterations}) reached")
            agent_response = self._handle_max_iterations_reached()
        
        
        # Stream the final response as a dedicated event
        self.streamer.emit_stream_event(
            "final_answer",
            {
                "content": agent_response,
                "agent": self.name,
            }
        )
        
        return {
                "summary": agent_response
            }

    async def arun_agent_cached(
        self,
        static_inputs: Dict[str, Any],
        dynamic_inputs: Dict[str, Any],
        chat_history: Optional[List[BaseMessage]] = None,
        scratchpad: Optional[List[Any]] = None
    ) -> dict[str, Any] | None:
        """
        Cached agent loop - uses cache builder for system prompt caching.
        Static messages are built once and reused across iterations.
        """
        self.count = 0
        self.last_tool_called = None
        if scratchpad is None:
            self.agent_scratchpad.clear()
        else:
            self.agent_scratchpad = scratchpad

        agent_response: str | None = None
        
        # ✅ Build static messages ONCE before the loop (handled internally by CachedPromptBuilder)
        static_messages = self.cache_builder._build_static_messages(
            cacheable_inputs=static_inputs,
            chat_history=chat_history
        )
        # ✅ Log cache stats once
        stats = self.cache_builder.get_cache_stats()
        self.logger.info(
            func_name="arun_agent_cached",
            msg=f"[CACHE] {stats['breakpoints_used']}/{stats['breakpoints_available']+stats['breakpoints_used']} breakpoints | TTL: {stats['cache_ttl']}"
        )

        while self.count < self.max_iterations:
            self.count += 1
            
            # ✅ Update dynamic inputs with current iteration state
            #dynamic_inputs["completed_files"] = self.get_completed_files_summary()
            dynamic_inputs["tool_call_summary"] = self._format_tool_call_summary()
            dynamic_inputs["iteration_progress"] = self._format_iteration_progress()
            
            # ✅ Build complete messages (combines static + dynamic) because we rebuild dynamic messages each iteration
            messages = self.cache_builder._build_complete_messages(
                static_messages=static_messages,
                dynamic_inputs=dynamic_inputs,
                scratchpad=self.agent_scratchpad
            )
            # print("========================================")
            # print("[ARUN_CACHE] INPUT MESSAGES", m    essages)
            # print("========================================")
            # ✅ Call LLM with tool binding
            response = await self.llm.bind_tools(
                self.tools + [self.final_answer_tool],
                tool_choice="any"
            ).ainvoke(messages)
            
            tool_calls = response.tool_calls
            
            print("=====================================")
            print(f"Agent Tool Calls for iteration: {self.count}")
            [print(tool_call["name"]) for tool_call in tool_calls]
            print("=====================================")
            
            # ✅ Log cache performance (only log when there's actual cache activity)
            # if hasattr(response, 'usage_metadata'):
            #     usage = response.usage_metadata
            #     if usage.get('cache_read_input_tokens', 0) > 0 or usage.get('cache_creation_input_tokens', 0) > 0:
            #         self._log_cache_performance(usage)

            # ✅ Record usage (if not in test mode)
            if not self.test_mode_config.enabled:
                usage_metadata: UsageMetadata = response.usage_metadata
                CreditManagement.log_llm_usage(
                    user_id=self.tool_runtime_args["user_id"],
                    project_id=self.tool_runtime_args["project_id"],
                    conversation_id=self.tool_runtime_args["thread_id"],
                    call_id=response.id,
                    model_config=self.model_config,
                    input_tokens=usage_metadata["input_tokens"],
                    output_tokens=usage_metadata["output_tokens"]
                )

            # ✅ Execute tools (same logic as before)
            priority_tools = []
            other_tools = []

            for tool_call in tool_calls:
                if self.is_priority_tool(tool_call["name"]):
                    priority_tools.append(tool_call)
                else:
                    other_tools.append(tool_call)

            tool_obs = []
            should_stop = False

            # Execute priority tools sequentially
            for tool_call in priority_tools:
                result = await self.aexecute_tool(tool_call)
                tool_obs.append(result.tool_message)
                
                if result.stop_signal != StopSignal.CONTINUE:
                    agent_response = result.final_answer_override
                    should_stop = True
                    break

            if should_stop:
                self.agent_scratchpad.extend([response] + tool_obs)
                break

            # Execute other tools in parallel
            if other_tools:
                other_results = await asyncio.gather(
                    *[self.aexecute_tool(tc) for tc in other_tools]
                )
                
                for result in other_results:
                    tool_obs.append(result.tool_message)
                    
                    if result.stop_signal != StopSignal.CONTINUE:
                        agent_response = result.final_answer_override
                        should_stop = True
                        break

            # Append to scratchpad
            self.agent_scratchpad.extend([response] + tool_obs)

            if should_stop:
                break

            # Update last tool called
            current_tool_names = [tc["name"] for tc in tool_calls]
            for tool_name in current_tool_names:
                if tool_name != self.final_answer_tool.name:
                    self.last_tool_called = tool_name
                    break

            # Check for final answer
            found_final_answer = False
            for tool_call in tool_calls:
                if tool_call["name"] == self.final_answer_tool.name:
                    agent_response = tool_call["args"]["summary"]
                    found_final_answer = True
                    break

            if found_final_answer:
                break

        # Handle max iterations
        if agent_response is None:
            print(f"[{self.name.upper()}] ERROR: Max iterations ({self.max_iterations}) reached")
            agent_response = self._handle_max_iterations_reached()
        
        # Stream the final response
        self.streamer.emit_stream_event(
            "final_answer",
            {
                "content": agent_response,
                "agent": self.name,
            }
        )
        
        return {"summary": agent_response}

    def process_agent_memory(self, agent_memory: List[AIMessage]) -> bool:
        """
        Process and store agent's output messages to memory.
        Should be called after agent completes its run. At the moment we store message outputs from the agents, generally
        final answer tool summaries of what they did. Potentially might miss out on actions and outcome of those actions,
        could look at making this a tool call.
        
        :Args:
            agent_memory: List of AIMessage objects produced by this agent
        
        :Returns:
            bool: True if successful, False otherwise
        """
        try:
            print(f"Process {self.name} memory", agent_memory)
            add_agent_messages_memory(self.name, self.tool_runtime_args["user_id"], self.tool_runtime_args["project_id"], self.tool_runtime_args["chat_session_id"], self.tool_runtime_args["thread_id"], agent_memory)
            return True
        except Exception as e:
            self.logger.error(func_name="process_agent_memory", msg=f"Error processing agent memory {e}")
            return False
    
    def get_agent_memory(self, query: str, agent_ids: AgentID) -> List[BaseMessage]:
        """
        :Description:
            Search through user memory and specific agent memory across the entire project. 
        """
        try:
            #Search through memories of user and specified agents
            memory = search_project_memories(query, self.tool_runtime_args["project_id"], self.tool_runtime_args["user_id"], agent_ids)
            return memory
        except Exception as e:
            self.logger.error(func_name="process_agent_memory", msg=f"Error processing agent memory {e}")
            raise e
            
    def _format_tool_call_summary(self, tool_history: Optional[List[ToolCallHistoryObject]] = None) -> str:
        """
        Format tool call history as clean natural language data.
        All warnings/instructions should be hardcoded in the prompt file.
        Returns empty placeholder if no data exists.

        Args:
            tool_history: Optional list of tool calls to format. If None, uses self.tool_call_history
            
        Returns:
            Formatted string of tool call history
        """
        lines = []
        # ✅ Use provided tool_history if exists, otherwise default to self.tool_call_history
        history_to_format = tool_history if tool_history is not None else self.tool_call_history
        
        # Section 1: Recent Tool Call History
        if history_to_format:
            for idx, call in enumerate(history_to_format, 1):
                status = "SUCCESS" if call.tool_success else "FAILED"
                prompt_safe_args = self._sanitize_tool_args_for_prompt(call.tool_name, call.tool_args)
                # ✅ Escape braces by doubling them
                args_str = json.dumps(prompt_safe_args) #str(call.tool_args).replace("{", "{{").replace("}", "}}")
                lines.append(f"{idx}. [{status}] {call.tool_name} :: Arguments → {args_str}")
                
                # ✅ Conditionally include tool output
                if self.config.include_tool_output_history and call.tool_output:
                    # Escape any template brackets in output
                    safe_output = escape_template_brackets(call.tool_output)
                    # Indent the output for readability
                    indented_output = indent_multiline(safe_output, indent_spaces=6)
                    lines.append(f"   └─ Output:")
                    lines.append(indented_output)
        
        else:
            lines.append("(No tool calls yet)")
        
        lines.append("")  # Separator between sections
        print("===================")
        print("FORMATTED TOOL CALL SUMMARY", {"\n".join(lines)})
        print("===================")
        
        return "\n".join(lines)

    def _format_iteration_progress(self) -> str:
        lines = []

        # Current progress
        lines.append(f"**Current Iteration: {self.count}/{self.max_iterations}**")
    

        # Iterations remaining
        remaining = self.max_iterations - self.count
        if remaining > 0:
            lines.append(f"Iterations remaining: {remaining}")

        return "\n".join(lines)

    def _handle_max_iterations_reached(self) -> str:
        """
        Hook for child classes to customize behavior when max iterations is reached.
        """
        return (
            "Agent reached maximum iterations without completing the task. "
            "This usually means the request was too complex or ambiguous. "
            "Please try breaking it into smaller, more specific requests."
        )

    def _after_tool_call(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any):
        """Hook for subclasses to observe tool usage, and potentially add logic after a tool call"""
        return None

    
