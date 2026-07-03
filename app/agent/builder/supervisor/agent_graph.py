from enum import Enum
from typing import Dict, List, Optional, Union

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.agent.base_tool_agent import ToolCallHistoryObject
from app.agent.builder.config import REASONING_LLM_MODEL
from app.agent.builder.supervisor.supervisor_agent import SupervisorAgent
from app.agent.builder.supervisor.task_types import SupervisorCoderAgentTask

from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.file_cache import FileCache
from app.credits.credit_management import CreditManagement
from app.services.pinecone.vector import vec_search_file_metadata
from app.util.llm_event_streamer import StreamEvent
from app.util.logger import AppLogger


class SupervisorGraphStage(Enum):
    SUPERVISOR = "supervisor"
    FINISH = "finish"


class AgentState(BaseModel):
    original_query: str
    current_prompt: str
    response: str | None
    research_context: str
    vector_search: Optional[str]
    tool_history: Optional[List[ToolCallHistoryObject]]
    task_list: List[SupervisorCoderAgentTask]
    thread_memory: List[Union[AIMessage, ToolMessage, HumanMessage]]
    current_stage: str


VECTOR_NODE = "vector_search"
SUPERVISOR_NODE = "supervisor"
FINISH_NODE = "finish"


def get_initial_state(query) -> AgentState:
    return AgentState(
        original_query=query,
        current_prompt=query,
        response=None,
        vector_search=None,
        research_context="",
        tool_history=[],
        task_list=[],
        thread_memory=[],
        current_stage="",
    )


class SupervisorGraph:
    def __init__(self, chat_args: ToolRuntimeArgs, product_document: str, file_cache: FileCache):
        self.chat_args = chat_args
        self.streamer = chat_args["streamer"]
        self.credit_manager = CreditManagement(chat_args["user_id"])
        self.file_cache = file_cache

        self.supervisor_agent = SupervisorAgent(
            model=REASONING_LLM_MODEL,
            tool_runtime_args=chat_args,
            product_document=product_document,
            file_cache=self.file_cache
        )

        # State to keep track of read files
        self.file_content_tracker: Dict[str, str] = {}

        # Flag to indicate to parent graph flow that need to flow towards build pipeline
        self.requires_build_pipeline = False

        self.logger = AppLogger(
            "app/agent/builder/agent_graph",
            chat_args["project_id"],
            chat_args["chat_session_id"],
            chat_args["thread_id"],
        )

        # Build graph after agent initialization
        self.graph = self._build_graph()

    def _build_graph(self):
        agent_graph = StateGraph(AgentState)
        agent_graph.add_node(VECTOR_NODE, self.vector_search)
        agent_graph.add_node(SUPERVISOR_NODE, self.supervisor)
        agent_graph.add_node(FINISH_NODE, self.finish_up)

        agent_graph.add_edge(START, VECTOR_NODE)
        agent_graph.add_edge(VECTOR_NODE, SUPERVISOR_NODE)
        agent_graph.add_edge(SUPERVISOR_NODE, FINISH_NODE)
        agent_graph.add_edge(FINISH_NODE, END)
        return agent_graph.compile()

    async def ainvoke(self, initial_prompt: str) -> AgentState:
        final_state = await self.graph.ainvoke(
            get_initial_state(initial_prompt),
            config={
                "configurable": {
                    "thread_id": self.chat_args["thread_id"],
                }
            },
        )
        return AgentState(**final_state)

    async def vector_search(self, state: AgentState) -> AgentState:
        """
        Pre-search vector DB to get initial relevant context.

        This runs BEFORE the supervisor agent, providing immediate context
        based on semantic similarity to the user's request.
        """
        self.logger.info(
            func_name="vector_search",
            msg=f"[VECTOR_SEARCH]: Starting semantic search for: {state.current_prompt}",
        )

        try:
            vector_results = vec_search_file_metadata(
                user_id=self.chat_args["user_id"],
                project_id=self.chat_args["project_id"],
                search_text=state.current_prompt,
                top_k=10,
            )

            self.logger.info(
                func_name="vector_search",
                msg=f"[VECTOR_SEARCH]: Found {len(vector_results)} relevant files",
            )

            formatted_context = self._format_vector_results(vector_results)

            if state.tool_history is None:
                state.tool_history = []

            state.tool_history.append(
                ToolCallHistoryObject(
                    tool_name="vector_search",
                    tool_output=formatted_context,
                    tool_args={},
                    tool_success=True,
                )
            )
            state.vector_search = formatted_context

            self.logger.info(
                func_name="vector_search",
                msg=f"[VECTOR_SEARCH]: Completed successfully. {formatted_context}",
            )

        except Exception as e:
            self.logger.error(
                func_name="vector_search",
                msg=f"[VECTOR_SEARCH]: Error during search: {e}",
            )

        return state

    def _format_vector_results(self, results: List[dict]) -> str:
        """Format vector search results into readable context for agents."""
        if not results:
            return "No relevant files found in codebase."

        formatted = ["=== RELEVANT FILES FROM CODEBASE ===\n"]

        for i, result in enumerate(results, 1):
            result_type = result.get("record_type", "file")
            label = "Chunk" if result_type == "chunk" else "File"
            formatted.append(f"{i}. [{label}] {result['file_path']}")
            formatted.append(f"   Purpose: {result.get('purpose', 'N/A')}")
            formatted.append(f"   Features: {', '.join(result.get('features', []))}")
            formatted.append(f"   Keywords: {', '.join(result.get('keywords', []))}")

            if result.get("defined_symbols"):
                formatted.append(f"   Exports: {', '.join(result['defined_symbols'][:5])}")

            if result.get("dependencies"):
                formatted.append(f"   Imports: {', '.join(result['dependencies'][:5])}")

            if result_type == "chunk":
                # Chunk hits are the precision layer of the retrieval system,
                # so we surface symbol, line range, and a short snippet.
                if result.get("symbol"):
                    formatted.append(f"   Symbol: {result['symbol']}")
                if result.get("start_line") and result.get("end_line"):
                    formatted.append(f"   Lines: {result['start_line']}-{result['end_line']}")
                snippet = (result.get("content") or "").strip()
                if snippet:
                    preview = "\n".join(snippet.splitlines()[:8])
                    formatted.append("   Snippet:")
                    formatted.append(f"   {preview}")

            formatted.append("")

        return "\n".join(formatted)

    async def supervisor(self, state: AgentState) -> AgentState:
        """
        Combined supervisor node: research + task generation in a single agent.

        The SupervisorAgent decides internally whether to:
        - Call final_answer (no build needed) → no tasks generated
        - Call generate_tasks (build needed) → structured tasks generated

        This replaces the separate research() and task_generation() nodes.
        """
        self.logger.info(func_name="supervisor", msg="[SUPERVISOR_NODE]: Started supervisor agent node")
        state.current_stage = SUPERVISOR_NODE

        vector_context = state.vector_search
        response = await self.supervisor_agent.ainvoke(state.current_prompt, vector_context)

        # Set user-facing response
        state.response = response.user_response

        # Merge tool results with existing context
        if response.research_result:
            state.tool_history.extend(response.research_result)

        # Append to supervisor graph memory thread
        state.thread_memory.append(AIMessage(response.user_response))

        # Propagate build pipeline flag to parent graph
        self.requires_build_pipeline = self.supervisor_agent.requires_build_pipeline

        # Handle task generation if tasks were produced
        if response.task_list:
            self.streamer.emit_event(
                StreamEvent(
                    type="generating_tasks_start",
                    data={"status_text": "Generating tasks to implement"},
                )
            )

            # Insert tasks into database
            await self.supervisor_agent.insert_full_task_list(response.task_list)
            state.task_list = response.task_list

            # Convert task list to JSON for frontend streaming
            task_list_json = self.supervisor_agent.parse_task_json(response.task_list)

            self.streamer.emit_stream_event(
                "generating_tasks_completed",
                {"task_list": task_list_json},
            )

            self.logger.info(
                func_name="supervisor",
                msg=f"[SUPERVISOR_NODE]: Generated {len(response.task_list)} tasks",
            )

        return state

    async def finish_up(self, state: AgentState) -> AgentState:
        return state
