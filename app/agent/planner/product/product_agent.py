from collections.abc import Sequence

from langchain_core.prompts import ChatPromptTemplate
from app.agent.base_structured_agent import BaseStructuredOutAgent
from app.agent.builder.utils_formatting import get_clean_schema
from app.agent.types import AgentBaseArgs
from app.credits.credit_management import CreditManagement
from app.memory.code.chat_memory.chat_memory import get_chat_context_with_fallback

from typing import Annotated
from langchain.schema import HumanMessage, SystemMessage, AIMessage
from langchain_core.messages import (
    BaseMessage,
)

from langgraph.graph import END, START, StateGraph, add_messages
from pydantic import BaseModel

from app.llms.get_llm import get_openrouter_llm
from typing import Annotated, Literal, TypedDict
from app.database.schemas import MessageRole
from app.database.operations import DatabaseOperations
from app.services.mem0.mem0_memory import add_messages_memory
from app.util.logger import AppLogger
from app.util.types.openrouter import Usage, UsageMetadata

 
#Structured output to enforce when running discussion node
class ProductDiscussionResponse(BaseModel):
    agent_response: str #Response to be sent back to User
    markdown_doc: str | None #Product requirement document in markdown format to be generated based on user's product vision


class ProductAgent(BaseStructuredOutAgent):
    
    def __init__(self, model, agent_base_args:AgentBaseArgs, product_doc: str | None = None):
        self.model = model
        self.product_doc = product_doc
        
        super().__init__(
            name="product_agent",
            model=model,
            system_prompt_path="planner/product/planner_v3.txt",    
            input_mapping_pipeline={
                "input": lambda x: x["input"],
                "chat_history": lambda x: x.get("chat_history", []),
                "product_document": lambda x: x.get("product_document", [])
            },
            agent_args=agent_base_args,
            output_structure=ProductDiscussionResponse,
            logger=AppLogger("app/agent/planner/product/product_agent", agent_base_args["project_id"], agent_base_args["chat_session_id"], agent_base_args["thread_id"])
        )
         

    async def arun(self, original_prompt: str) -> ProductDiscussionResponse:
        """
        :Description: 
            Prompts product agent to respond to user or update PRD.
        
        :Returns:
            agent_response -> Text response from the product agent LLM
            markdown_doc -> Updated markdown document of PRD modified by LLM
        """
        try:
            thread_context = self.get_agent_memory(
                query=original_prompt,
                agent_ids=['product_agent', 'supervisor_task_agent']
            )

            print("[thread_context] THREAD MEMORY RETRIEVED", thread_context)

            product_agent_response:ProductDiscussionResponse = await self.arun_agent(
                {
                    "input": f"<USER_MESSAGE>{original_prompt}</USER_MESSAGE>",
                    "chat_history": thread_context,
                    "product_document": self.product_doc
                }
            )
            
            #Update agent memory
            self.process_agent_memory([AIMessage(product_agent_response.agent_response)])
            
            # Return the outputs
            return ProductDiscussionResponse(
                agent_response=product_agent_response.agent_response,
                markdown_doc=product_agent_response.markdown_doc
            )
        except Exception as e:
            self.logger.error(func_name="arun", msg=e)
            raise e


    