from asyncio import current_task
from enum import Enum
import json
from typing import Any, Dict, List, Literal, Optional, Union

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel
from zep_cloud.types import user


from app.agent.base_tool_agent import ToolCallHistoryObject
from app.agent.builder.config import QUICK_LLM_MODEL, REASONING_LLM_MODEL
from app.agent.builder.supervisor.research.research_agent import ResearchAgent
from app.agent.builder.supervisor.task_generation.task_agent import TaskAgent
from app.agent.builder.supervisor.task_types import SupervisorCoderAgentTask

from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.file_cache import FileCache
from app.agent.types import AgentBaseArgs
from app.credits.credit_management import CreditManagement
from app.services.pinecone.vector import vec_search_file_metadata
from app.util.llm_event_streamer import StreamEvent
from app.util.logger import AppLogger


 
class SupervisorGraphStage(Enum):
    RESEARCHING = "researching"
    TASK = "task"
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
RESEARCH_NODE = "research"
TASK_NODE = "task"
FINISH_NODE = "finish"


def get_initial_state(query) -> AgentState:
    return AgentState(
        original_query=query,
        current_prompt=query,
        response = None, #AI response from research agent
        vector_search = None,
        research_context = "", 
        tool_history=[],#Output of research tools in one string
        task_list = [],
        thread_memory = [],
        current_stage="",
    )


class SupervisorGraph:
    def __init__(self, chat_args:ToolRuntimeArgs, product_document: str, file_cache: FileCache):
        self.chat_args = chat_args
        self.streamer = chat_args["streamer"]
        self.credit_manager = CreditManagement(chat_args["user_id"])
        self.file_cache = file_cache
        self.graph = self._build_graph()

        self.research_agent = ResearchAgent(
            model=REASONING_LLM_MODEL,
            tool_runtime_args=chat_args,
            product_document=product_document,
            file_cache=self.file_cache
        )
        
        self.task_agent = TaskAgent(
            model=REASONING_LLM_MODEL,
            agent_args=AgentBaseArgs(
                project_id=chat_args["project_id"],
                chat_session_id=chat_args["chat_session_id"],
                user_id=chat_args['user_id'],
                thread_id=chat_args["thread_id"]
            ),
            product_document=product_document,
            repo_manager=chat_args["repo_manager"]
        )
        #State to keep track of read files
        self.file_content_tracker: Dict[str,str] = {}

        #Flag to indicate to parent graph flow that need to flow towards build pipeline
        self.requires_build_pipeline = False 
        #Flag indicating for this supervisor graph flow that task generation is needed. 
        self.generate_tasks = False
        self.logger = AppLogger("app/agent/builder/agent_graph", chat_args["project_id"], chat_args["chat_session_id"], chat_args["thread_id"])
   

    def _build_graph(self):
        agent_graph = StateGraph(AgentState)
        agent_graph.add_node(VECTOR_NODE, self.vector_search)
        agent_graph.add_node(RESEARCH_NODE, self.research)
        agent_graph.add_node(TASK_NODE, self.task_generation)
        agent_graph.add_node(FINISH_NODE, self.finish_up)

        #agent_graph.add_edge(START, TEMPLATE_NODE)
        agent_graph.add_edge(START, VECTOR_NODE)
        agent_graph.add_edge(VECTOR_NODE, RESEARCH_NODE)
        agent_graph.add_conditional_edges(
            RESEARCH_NODE,
            self.route_after_research,
            {
                "skip": FINISH_NODE,
                "continue": TASK_NODE,
            },
        )
        agent_graph.add_edge(TASK_NODE, FINISH_NODE)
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

    def route_after_research(self, state: AgentState) -> str:
        """Determine whether to skip directly to finsh node or continue on to task generation."""
        if self.generate_tasks:
            return "continue"
        return "skip"

    async def vector_search(self, state: AgentState) -> AgentState:
        """
        Pre-search vector DB to get initial relevant context.
        
        This runs BEFORE the research agent, providing immediate context
        based on semantic similarity to the user's request.
        """
        self.logger.info(
            func_name="vector_search",
            msg=f"[VECTOR_SEARCH]: Starting semantic search for: {state.current_prompt}"
        )
        
        try:
            # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
            # SEMANTIC SEARCH: Get relevant files from vector DB
            # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
            vector_results = vec_search_file_metadata(
                user_id=self.chat_args["user_id"],
                project_id=self.chat_args["project_id"],
                search_text=state.current_prompt,
                top_k=10  # Get top 10 most relevant files
            )
            
            self.logger.info(
                func_name="vector_search",
                msg=f"[VECTOR_SEARCH]: Found {len(vector_results)} relevant files"
            )
            
            print("VECTOR RESULTS:", vector_results)
            
            # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
            # FORMAT RESULTS: Create structured context
            # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
            formatted_context = self._format_vector_results(vector_results)
            
            # Store in state for research agent
            if state.tool_history is None:
                state.tool_history = []
            
            # Add vector search results to research context list.  
            state.tool_history.append(ToolCallHistoryObject(tool_name="vector_search", tool_output=formatted_context, tool_args={}, tool_success=True))
            state.vector_search = formatted_context

            self.logger.info(
                func_name="vector_search",
                msg=f"[VECTOR_SEARCH]: Completed successfully. {formatted_context}"
            )
            
        except Exception as e:
            self.logger.error(
                func_name="vector_search",
                msg=f"[VECTOR_SEARCH]: Error during search: {e}"
            )
            # Don't fail - just continue without vector context
            pass
        
        return state
    
    def _format_vector_results(self, results: List[dict]) -> str:
        """
        Format vector search results into readable context for agents.
        
        Creates a structured summary that agents can easily understand.
        """
        if not results:
            return "No relevant files found in codebase."
        
        formatted = ["=== RELEVANT FILES FROM CODEBASE ===\n"]
        
        for i, result in enumerate(results, 1):
            formatted.append(f"{i}. {result['file_path']}")
            formatted.append(f"   Purpose: {result.get('purpose', 'N/A')}")
            formatted.append(f"   Features: {', '.join(result.get('features', []))}")
            formatted.append(f"   Keywords: {', '.join(result.get('keywords', []))}")
            
            if result.get('defined_symbols'):
                formatted.append(f"   Exports: {', '.join(result['defined_symbols'][:5])}")
            
            if result.get('depends_on'):
                formatted.append(f"   Imports: {', '.join(result['depends_on'][:5])}")
            
            formatted.append("")  # Blank line between files
        
        return "\n".join(formatted)

    async def research(self, state: AgentState) -> AgentState:
        """
        :Description:
            Research agent with OPTIONAL tool usage.
            
            Now receives initial vector search results. Agent decides if it needs
            MORE context via tools, or if the vector results are sufficient.
        """
        self.logger.info(func_name="research", msg=f"[RESEARCH_NODE]: Started research agent node")
        state.current_stage = RESEARCH_NODE
        
        vector_context = state.vector_search
        response = await self.research_agent.ainvoke(state.current_prompt, vector_context)
        
        state.response = response.user_response
        # Merge tool results with existing context
        if response.research_result:
            state.tool_history.extend(response.research_result)
        
        #Append research agent response to supervisor graph memory thread
        state.thread_memory.append(AIMessage(response.user_response))

        #Propogate as to make sure builder graph gets this variable
        self.requires_build_pipeline = self.research_agent.requires_build_pipeline
        #Set flag if we need to generate tasks
        self.generate_tasks = self.research_agent.task_generation
        
        #Pass in tool history which includes vector search and research agent results
        state.research_context = self.research_agent._format_tool_call_summary(state.tool_history)
        return state
    
    async def task_generation(self, state: AgentState) -> AgentState:
        """
        :Description:
            Invokes Task Agent with research context from research agent to generate structured task output
            Inserts the task list to the task table in the backend.
        """
        self.logger.info(func_name="task_generation", msg=f"[TASK_NODE]: Started task agent node")
        
        state.current_stage = TASK_NODE

        
        self.streamer.emit_event(StreamEvent(
            type="generating_tasks_start",
            data={"status_text": "Generating tasks to implement"},
        ))
        
        self.logger.info(func_name="task_generation", msg="Task Agent Research Context")
        self.logger.info(func_name="task_generation", msg=state.research_context)

        task_response = await self.task_agent.ainvoke(state.research_context, state.original_query)
        
        #Add task list to backend
        await self.task_agent.insert_full_task_list(task_response.task_list)
        state.task_list = task_response.task_list
        
        #Convert task list to full json to stream to frontend
        task_list_json = self.task_agent.parse_task_json(task_response.task_list)
        
        #Log to check output
        # self.logger.info(
        #     func_name="task_generation",
        #     msg=json.dumps(
        #         [t.model_dump() for t in task_list_json],
        #         indent=2,
        #         ensure_ascii=False,
        #     ),
        # )

        self.streamer.emit_stream_event(
            "generating_tasks_completed",
            {"task_list": task_list_json},
        )

        return state

    async def finish_up(self, state: AgentState) -> AgentState:

        #Not sure what to clean up here

        return state
        
        
