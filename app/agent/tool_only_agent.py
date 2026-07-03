import asyncio
from typing import Any

from langchain_core.messages import ToolCall, ToolMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, Tool
import os
from app.agent.builder.config import MODEL_CONFIG
from app.agent.developer.tools.utils import ToolRuntimeArgs, run_async_from_sync
from app.agent.utils import load_prompt
from app.credits.credit_management import CreditManagement
from app.llms.get_llm import get_openrouter_llm

from app.util.logger import AppLogger
from app.util.types.openrouter import UsageMetadata


class ToolOnlyAgent:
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
    ):
        self.name = name
        self.model = model
        self.model_config = MODEL_CONFIG[model]
        self.max_iterations = max_iterations
        self.tools = tools
        self.final_answer_tool = final_answer_tool
        self.name2tool = {tool.name: tool for tool in self.tools + [final_answer_tool]}
        self.tool_runtime_args = tool_runtime_args
        self.streamer = tool_runtime_args["streamer"]

        self.count = 0
        self.last_tool_called = None  # Track last tool to prevent infinite loops

        self.llm = get_openrouter_llm(self.model)
        
        # self.llm = OpenRouterTrackedLLM(
        #     model=self.model,
        #     temperature=0.0,
        #     max_retries=3,
        #     timeout=60.0,
        #     streaming=True,
        #     base_url="https://openrouter.ai/api/v1",
        #     api_key=os.environ["OPEN_ROUTER_API"],
        #     callbacks=[UsageTracker()],
        #     model_kwargs={"extra_body": {"usage": {"include": True}}},
        # )

        self.prompt = ChatPromptTemplate.from_messages(
            [
                ("system", load_prompt(system_prompt_path)),
                MessagesPlaceholder(variable_name="chat_history"),
                ("human", "{input}"),
                MessagesPlaceholder(variable_name="agent_scratchpad"),
            ],
        )
        self.logger = AppLogger("app/agent/tool_only_agent", tool_runtime_args["project_id"], tool_runtime_args["chat_session_id"], tool_runtime_args["thread_id"])
        self.agent_scratchpad = []

        self.agent = (
            input_mapping_pipeline
            | self.prompt
            | self.llm.bind_tools(tools + [final_answer_tool], tool_choice="any")
        )

    def execute_tool(self, tool_call: ToolCall):
        """Sync wrapper around async execute_tool implementation."""
        return run_async_from_sync(self.aexecute_tool, tool_call)

    async def aexecute_tool(self, tool_call: ToolCall):
        tool_id = tool_call["id"]
        tool_name = "unknown"
        tool_args: dict[str, Any] = {}
        tool_out: Any = None
        stop_now = False
        custom_tool_message: ToolMessage | None = None

        try:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            # add a print so we can see intermediate steps
            # print(
            #     f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name}({tool_args})",
            # )
            print(f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name}")
            print("Tool args:", tool_args)

            self.logger.info(func_name="aexecute_tool", msg=f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name} \n Tool Args: {tool_args}")
            config: RunnableConfig = {"configurable": self.tool_runtime_args}
            tool: Tool = (
                self.final_answer_tool
                if tool_name == self.final_answer_tool.name
                else self.name2tool[tool_name]
            )

            self.streamer.emit_stream_event(
                "tool_call_start",
                {
                    "tool_id": tool_id,
                    "tool_name": tool_name,
                    "tool_args": tool_args,
                },
            )

            if tool.coroutine:
                tool_out = await tool.ainvoke(tool_args, config)
            else:
                tool_out = tool.invoke(tool_args, config)

 
            #  Special case: check_integration returned exists=True
            if tool_name == "check_integration" and isinstance(tool_out, dict):
                if not tool_out.get("integration_exists", False):
                    self.logger.info(func_name="aexecute_tool",  msg=f"Check integration tool returning stop signal {tool_out}")
                    custom_tool_message = ToolMessage(
                        content=(
                            f"<tool_call_metadata>\n"
                            f"Tool name: {tool_name}\n"
                            f"Integration already exists. Short-circuiting.\n"
                            f"</tool_call_metadata>\n"
                            f"<tool_response>{tool_out}</tool_response>"
                        ),
                        tool_call_id=tool_id,
                    )
                    stop_now = True

        except Exception as e:
            self.logger.error(func_name="aexecute_tool",  msg=f"[{self.name}] Error (execute_tool): {e}")
            tool_out = f"Error: Unable to execute tool - {e}"

        self.streamer.emit_stream_event(
            "tool_call_complete",
            {
                "tool_id": tool_id,
            },
        )
        self.logger.info(func_name="aexecute_tool", msg=f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name} :: Tool Call Completed")

        if custom_tool_message is None:
            response = (
                f"""
                    <tool_call_metadata>
                        Tool name: {tool_name}
                        Number of tool calls made so far: {self.count}
                    </tool_call_metadata>
                    <tool_response>
                        {tool_out}
                    </tool_response>"""
            ).strip()

            tool_message = ToolMessage(
                content=f"{response}",
                tool_call_id=tool_id,
            )
        else:
            tool_message = custom_tool_message

        print(f"[{self.name.upper()}] {tool_id}: {self.count}: {tool_name}")
        print(tool_out)

        self._after_tool_call(tool_name, tool_args, tool_out)

        return tool_message, stop_now

    def run_agent(self, agent_input: dict[str, Any]) -> dict[str, Any] | None:
        """Sync wrapper around async run_agent implementation."""
        return run_async_from_sync(self.arun_agent, agent_input)

    
    async def arun_agent(self, agent_input: dict[str, Any]) -> dict[str, Any] | None:
        self.count = 0
        self.last_tool_called = None
        self.agent_scratchpad.clear()

        final_answer_args: dict | None = None
        while self.count < self.max_iterations:
            priority_tools = []
            other_tools = []

            self.count += 1
            # invoke a step for the agent to generate a tool call
            #self.logger.info(func_name="arun_agent", msg=f"LLM Input :: {agent_input}")
            response = await self.agent.ainvoke(agent_input)
            tool_calls = response.tool_calls
            #Dont want to log coder output for now just supervisor and planner
            if self.name != "developer_coder":
                safe_response = str(response).replace("{", "(").replace("}", ")")
                self.logger.info(func_name="arun_agent", msg=f"[{self.name}]--Response :: {safe_response}")


            #Grab invoke usage metadata and record usage
            usage_metadata: UsageMetadata = response.usage_metadata
            CreditManagement.log_llm_usage(
                user_id=self.tool_runtime_args["user_id"],
                project_id=self.tool_runtime_args["project_id"],
                conversation_id=self.tool_runtime_args["thread_id"],
                call_id= response.id,
                model_config=self.model_config,
                input_tokens=usage_metadata["input_tokens"],
                output_tokens=usage_metadata["output_tokens"]
            )

            # Split tool calls
            for tool_call in tool_calls:
                if tool_call["name"] == "check_integration":
                    priority_tools.append(tool_call)
                else:
                    other_tools.append(tool_call)

            tool_obs = []
            stop_now = False

            # Run priority tools sequentially
            for tool_call in priority_tools:
                obs, should_stop = await self.aexecute_tool(tool_call)
                tool_obs.append(obs)
                if should_stop:
                    #TODO Currently just hardcoded for supabase lol since its the only scenario but in the future will change this
                    self.logger.info(func_name="arun_agent", msg=f"Should Stop triggered, final answer args set")
                    final_answer_args = {
                        "summary": (
                            "Based on your needs it looks like you need a database + auth setup! "
                            "Before I can continue, you'll need to connect to Supabase so I can setup a backend for you. "
                            "Once that's done, I'll be able to proceed smoothly 🚀."
                        ),
                    }

                    stop_now = True
                    break  # Exit early and don't run other tool calls in parallel

            if stop_now:
                self.agent_scratchpad.extend([response] + tool_obs)
                #print("Agent scratchpad after stop now flag", self.agent_scratchpad)
                break  # stop the outer agent loop

            # Run all other tools in parallel (if we didn’t stop)
            if other_tools:
                other_results = await asyncio.gather(
                    *[self.aexecute_tool(tc) for tc in other_tools],
                )
                tool_obs.extend([obs for obs, _ in other_results])

            # Append the response (with all tool calls) and all tool observations to the scratchpad
            self.agent_scratchpad.extend([response] + tool_obs)

            # Validate tool usage to prevent infinite loops
            current_tool_names = [tc["name"] for tc in tool_calls]

            # Check for consecutive progress_update calls
            if "progress_update" in current_tool_names and self.last_tool_called == "progress_update":
                print(f"[{self.name.upper()}] ERROR: Consecutive progress_update calls detected - forcing termination")
                final_answer_args = {
                    "summary": (
                        "Agent error: Attempted to call progress_update twice in a row without taking action. "
                        "This violates the agent's communication protocol. Please try rephrasing your request."
                    ),
                }
                break

            # Check for request_user_input without immediate final_answer
            if self.last_tool_called == "request_user_input" and self.final_answer_tool.name not in current_tool_names:
                print(f"[{self.name.upper()}] ERROR: request_user_input not followed by final_answer - forcing termination")
                # Auto-inject final_answer
                final_answer_args = {
                    "summary": (
                        "I need your input to proceed. Please provide the requested information and I'll continue."
                    ),
                }
                break

            # Update last tool called (use the first non-final_answer tool)
            for tool_name in current_tool_names:
                if tool_name != self.final_answer_tool.name:
                    self.last_tool_called = tool_name
                    break

            # If the tool call is the final answer tool, we stop
            found_final_answer = False
            for tool_call in tool_calls:
                if tool_call["name"] == self.final_answer_tool.name:
                    final_answer_args = tool_call["args"]
                    found_final_answer = True
                    break

            #  Break the loop if we found a final answer
            if found_final_answer:
                break

        # If we hit max iterations without final_answer, return helpful error
        if final_answer_args is None:
            print(f"[{self.name.upper()}] ERROR: Max iterations ({self.max_iterations}) reached without final_answer")
            final_answer_args = {
                "summary": (
                    "Agent reached maximum iterations without completing the task. "
                    "This usually means the request was too complex or ambiguous. "
                    "Please try breaking it into smaller, more specific requests."
                ),
            }

        return final_answer_args

    def _after_tool_call(self, tool_name: str, tool_args: dict[str, Any], tool_out: Any):
        """Hook for subclasses to observe tool usage, and potentially add logic after a tool call"""
        return None


# class OpenRouterTrackedLLM(ChatOpenAI):
#     async def ainvoke(self, input, config=None, **kwargs):
#         response = await super().ainvoke(input, config, **kwargs)
#         print("OpenRouterTrackedLLM Response:", response)
#         print("Metadata:", response.response_metadata)
#         usage:Usage = response.response_metadata.get("token_usage")

#         if usage:
#             print("Usage:", usage)
#             # Example: Save to Supabase or track credits here

#         return response

# from langchain.callbacks.base import AsyncCallbackHandler

# class UsageTracker(AsyncCallbackHandler):
#     async def on_llm_end(self, response, **kwargs):
#         print("IN USAGE TRACKER RESPONSE", response)

#         # Iterate through generations to safely extract usage
#         for gen_list in response.generations:
#             for generation in gen_list:
#                 print("GENERATION:", generation)
#                 usage = generation.response_metadata.get("token_usage")
#                 if usage:
#                     print("LLM usage captured in callback:", usage)
