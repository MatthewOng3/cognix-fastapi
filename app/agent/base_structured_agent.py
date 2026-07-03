import asyncio
from dataclasses import dataclass
from enum import Enum
from gc import enable
from typing import Any, Dict, List, Optional

from langchain.schema import AIMessage, BaseMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
import os

from pydantic import BaseModel

 
from app.agent.builder.config import MODEL_CONFIG
from app.agent.developer.tools.utils import ToolRuntimeArgs, run_async_from_sync
from app.agent.types import AgentBaseArgs, AgentID
from app.agent.utils import load_prompt
from app.credits.credit_management import CreditManagement
from app.llms.get_llm import get_openrouter_llm

from app.llms.prompt_caching import CachedPromptBuilder
from app.services.mem0.mem0_add_memory import add_agent_messages_memory
from app.services.mem0.mem0_memory_retrieval import search_project_memories
from app.util.logger import AppLogger
from app.util.types.openrouter import UsageMetadata


class BaseStructuredOutAgent:
    def __init__(
        self,
        name: AgentID,
        model: str,
        system_prompt_path: str,
        agent_args: AgentBaseArgs,
        input_mapping_pipeline: dict[str, Any],
        output_structure: BaseModel,
        logger: AppLogger,
        enable_caching: bool = False,
        timeout: float = 180.0,
    ):
        self.name = name
        self.model = model
        self.model_config = MODEL_CONFIG[model]
        self.agent_args = agent_args
        self.count = 0
        self.output_structure = output_structure

        # Check if caching is supported
        self.caching_enabled = getattr(self.model_config, 'cache', False) and enable_caching
        
        # Load static prompt
        self.static_prompt = load_prompt(system_prompt_path)
        
        # Initialize cache builder
        self.cache_builder = CachedPromptBuilder(
            static_system_prompt=self.static_prompt,
            enable_caching=self.caching_enabled,
            cache_ttl="1h",
            max_breakpoints=4
        )
        # Store pipeline for identifying cacheable vars
        self.input_pipeline = input_mapping_pipeline
        

        self.llm = get_openrouter_llm(self.model, timeout=timeout)
        
        #For non cached agents, default method
        self.prompt = ChatPromptTemplate.from_messages(
            [
                ("system", load_prompt(system_prompt_path)),
                MessagesPlaceholder(variable_name="chat_history"),
                ("human", "{input}"),
                # MessagesPlaceholder(variable_name="agent_scratchpad"),
            ],
        )
        # Build the agent chain with structured output
        self.agent = input_mapping_pipeline | self.prompt  | self.llm.with_structured_output(output_structure, strict=True)
        self.logger = logger
        # ✅ Log caching status
        if self.caching_enabled:
            ttl = self.cache_builder.cache_ttl or '5min'
            self.logger.info(
                func_name="__init__",
                msg=f"[{self.name}] Prompt caching ENABLED (TTL: {ttl})"
            )
        else:
            self.logger.info(
                func_name="__init__",
                msg=f"[{self.name}] Prompt caching DISABLED"
            )

    def run_agent(self, agent_input: dict[str, Any]) -> dict[str, Any] | None:
        """Sync wrapper around async run_agent implementation."""
        return run_async_from_sync(self.arun_agent, agent_input)

    async def arun_agent_auto(
        self,
        static_inputs: Dict[str, Any],
        dynamic_inputs: Dict[str, Any],
        chat_history: Optional[List[BaseMessage]] = None
    ) -> BaseModel | None:
        """
        Smart method - automatically uses cached version if caching is enabled,
        otherwise falls back to traditional method.
        
        Args:
            static_inputs: Static/semi-static inputs to cache
                Example: {"task_structure": "...", "style_presets": "..."}
            dynamic_inputs: Inputs that change every request
                Example: {"input": "user query", "research_context": "..."}
            chat_history: Previous conversation messages
            
        Returns:
            Structured output model instance
        """
        # ✅ If caching not supported, combine inputs and use old method
        if not self.caching_enabled:
            combined_inputs = {**static_inputs, **dynamic_inputs}
            if chat_history:
                combined_inputs["chat_history"] = chat_history
            
            self.logger.info(
                func_name="arun_agent_auto",
                msg=f"[{self.name}] Caching not supported or enabled, using traditional method"
            )
            return await self.arun_agent(combined_inputs)
        
        # ✅ Use cached method
        return await self.arun_agent_cached(
            cacheable_inputs=static_inputs,
            dynamic_inputs=dynamic_inputs,
            chat_history=chat_history
        )

    async def arun_agent(self, agent_input: dict[str, Any]) -> BaseModel | None:
        """
        :Description:
            Traditional LLm invokation without caching, to get structured output. 
        """

        try:
            # Invoke agent 
            response = await self.agent.ainvoke(agent_input)
             
            # Record usage
            # usage_metadata: UsageMetadata = response.usage_metadata
            # CreditManagement.log_llm_usage(
            #     user_id=self.tool_runtime_args["user_id"],
            #     project_id=self.tool_runtime_args["project_id"],
            #     conversation_id=self.tool_runtime_args["thread_id"],
            #     call_id=response.id,
            #     model_config=self.model_config,
            #     input_tokens=usage_metadata["input_tokens"],
            #     output_tokens=usage_metadata["output_tokens"]
            # )

            return response
        except Exception as e:
            print(e)

    async def arun_agent_cached(self, cacheable_input: Dict[str, Any], dynamic_input: Dict[str, Any], chat_history: List[BaseMessage] = []) -> BaseModel | None:
       
        try:

            # Build messages with caching
            messages = self.cache_builder.build_messages(
                cacheable_inputs=cacheable_input,
                dynamic_inputs=dynamic_input,
                chat_history=chat_history
            )
 
            # ✅ Call LLM with structured output
            response = await self.llm.with_structured_output(
                self.output_structure,
                strict=True
            ).ainvoke(messages)
            
            # ✅ Log cache performance from response
            if self.caching_enabled and hasattr(response, 'usage_metadata'):
                self._log_cache_performance(response.usage_metadata)
            
            return response
        except Exception as e:
            self.logger.error(func_name="arun_agent_cached", msg=f"Error: {e}")
            raise

    def process_agent_memory(self, agent_memory: List[AIMessage]) -> bool:
        """
        Process and store agent's output messages to memory.
        Should be called after agent completes its turn.
        
        :Args:
            agent_memory: List of AIMessage objects produced by this agent
        
        :Returns:
            bool: True if successful, False otherwise
        """
        try:
            add_agent_messages_memory(self.name, self.agent_args["user_id"], self.agent_args["project_id"], self.agent_args["chat_session_id"], self.agent_args["thread_id"], agent_memory)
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
            memory = search_project_memories(query, self.agent_args["project_id"], self.agent_args["user_id"], agent_ids)
            return memory
        except Exception as e:
            self.logger.error(func_name="process_agent_memory", msg=f"Error processing agent memory {e}")
            raise e

    def _log_cache_performance(self, usage: Dict[str, Any]):
        """Log cache hit/miss statistics."""
        cache_read = usage.get('cache_read_input_tokens', 0)
        cache_write = usage.get('cache_creation_input_tokens', 0)
        total_input = usage.get('input_tokens', 0)
        
        if cache_read > 0:
            savings = cache_read * 0.9
            hit_rate = (cache_read / total_input * 100) if total_input > 0 else 0
            self.logger.info(
                func_name="arun_agent",
                msg=f"[CACHE HIT] {cache_read} tokens ({hit_rate:.0f}%) | Saved ~{savings:.0f} tokens"
            )
        
        if cache_write > 0:
            self.logger.info(
                func_name="arun_agent",
                msg=f"[CACHE MISS] Wrote {cache_write} tokens (1.25x cost)"
            )