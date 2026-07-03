
from langchain_core.prompts import ChatPromptTemplate
from app.agent.builder.config import REASONING_LLM_MODEL
from app.agent.planner.product.product_agent import ProductAgent
from app.agent.types import AgentBaseArgs
from app.memory.code.chat_memory.chat_memory import get_chat_context_with_fallback

from typing import Annotated, List, Union
from langchain.schema import HumanMessage, AIMessage

from langgraph.graph import END, START, StateGraph 
from pydantic import BaseModel
from app.database.operations import DatabaseOperations
from app.services.mem0.mem0_add_memory import add_user_messages_memory
from app.services.mem0.mem0_memory import add_messages_memory
from app.util.logger import AppLogger
from app.util.types.openrouter import Usage, UsageMetadata

#============Define Types=============
class PlannerAgentState(BaseModel):
    #status: Literal["MEMORY_UPDATE", "COMPLETED", "FAILED", "IDLE"] #Status of outcome of workflow if it failed, or which stage is it at.
    thread_memory: List[AIMessage]#Annotated[Sequence[BaseMessage], add_messages]
    input_prompt: str #Prompt user sends
    markdown_doc: str | None #Starts off empty but if its present then insert into db 
    product_agent_response: str
    #tasks: list[str] #Not sure what this is used for yet

#Structured output to enforce when running discussion node
class ProductDiscussionResponse(BaseModel):
    user_response: str #Response to be sent back to User
    markdown_doc: str | None #Product requirement document in markdown format to be generated based on user's product vision


PRODUCT_DISCUSSION_NODE = "Planning"
GENERATE_DOC_NODE = "Generate-Doc"
UPDATE_MEMORY_THREAD = "update-memory"



def get_initial_state(query: str) -> PlannerAgentState:
    return PlannerAgentState(
        thread_memory=[], #Mainly only agent response
        input_prompt=query,
        markdown_doc=None,
        product_agent_response=""
    )


class PlannerAgentGraph:
    
    def __init__(self, user_id: str, project_id: str, chat_session_id: str, thread_id: str, product_doc: str | None = None):
        
        self.base_args  = AgentBaseArgs(
            user_id=user_id,
            project_id=project_id,
            chat_session_id=chat_session_id,
            thread_id=thread_id
        )
        self.product_doc = product_doc
        self.chat_session_id = chat_session_id
        
        self.product_agent = ProductAgent(REASONING_LLM_MODEL, self.base_args, product_doc)
        
        self.graph = self._build_graph()
        
        self.logger = AppLogger("app/agent/planner/planner_agent_graph", project_id, chat_session_id, thread_id)
        

    async def async_setup(self):
        self.graph = await self._build_graph()

    def _build_graph(self):
        """
        :Description:
            Build graph workflow for the product planning agent, main goal is to get more information on user's
            product idea and build the product requirement document. 
        """
        agent_graph = StateGraph(PlannerAgentState)

        #======NODES======
        agent_graph.add_node(PRODUCT_DISCUSSION_NODE, self.discussion)
        agent_graph.add_node(GENERATE_DOC_NODE, self.generate_doc)
        agent_graph.add_node(UPDATE_MEMORY_THREAD, self.update_memory)

        #======EDGES======
        #Collaboration between user and AI , sends a call to LLM to return to user
        agent_graph.add_edge(START, PRODUCT_DISCUSSION_NODE) 
        agent_graph.add_conditional_edges(PRODUCT_DISCUSSION_NODE, self.should_generate_doc)
        agent_graph.add_edge(GENERATE_DOC_NODE, UPDATE_MEMORY_THREAD)
        
        agent_graph.add_edge(UPDATE_MEMORY_THREAD, END)

        return agent_graph.compile()
    
    async def ainvoke(self, initial_prompt: str) -> PlannerAgentState:
        final_state = await self.graph.ainvoke(
            get_initial_state(initial_prompt),
            config={
                "configurable": {
                    "thread_id": self.base_args["thread_id"],
                }
            },
        )
        return PlannerAgentState(**final_state)

    def update_memory(self, state: PlannerAgentState) -> PlannerAgentState:
        """
        :Description:
            Function to update memory for a conversation after each run of the agent. 
        """
        try:
 
            add_user_messages_memory(self.base_args["user_id"], self.base_args['project_id'], self.chat_session_id, self.base_args["thread_id"], [HumanMessage(state.input_prompt)])
        except Exception as e:
            print("Error (update_memory) in product agent", e)
        return state

    async def discussion(self, state: PlannerAgentState) -> PlannerAgentState:
        """
        :Description:
            This node breaks down the input prompt into small, more easily digestible instructions
        """
        try:

            #Output object of user_response and markdown_doc
            response = await self.product_agent.arun(state.input_prompt)
 
            agent_response = getattr(response, "agent_response", "Error with product AI response")

            #Add AI response to messages array
            new_messages = state.thread_memory + [AIMessage(agent_response)]
            #print("FINAL MESSAGES", new_messages)
            # Default update dictionary
            update_fields = {"thread_memory": new_messages, "product_agent_response": agent_response}
    

            if response.markdown_doc is not None:
                update_fields["markdown_doc"] = response.markdown_doc
            elif self.product_doc is not None:
                update_fields["markdown_doc"] = self.product_doc
            
            return state.model_copy(update=update_fields)
        except Exception as e:
            print("Error with discussion node", e)
            state.product_agent_response = e
            return state

    async def generate_doc(self, state: PlannerAgentState) -> PlannerAgentState:
        """
        :Description:
            Insert markdown document generated to database 
        """
        if state.markdown_doc is not None:
            await DatabaseOperations.update_product_doc(
                project_id=self.base_args["project_id"],
                document=state.markdown_doc
            )
            
        return state

    async def should_generate_doc(self,state: PlannerAgentState):
        """
        :Description:
            Condition to be used to call generate_doc node or not, lowkey idk why I Did this lol 
            could use tool_calling instead tbh
        """
        if state.markdown_doc is not None:
            return GENERATE_DOC_NODE
        #If not generating doc node, we just update memoery and then reaches end after
        return UPDATE_MEMORY_THREAD

