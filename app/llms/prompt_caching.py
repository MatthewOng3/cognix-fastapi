# app/llms/prompt_caching.py
from typing import Any, Dict, List, Optional, Literal

class CachedPromptBuilder:
    """
    Builds messages for LLM with automatic prompt caching.
    Caches the static system prompt across multiple agent invocations.
    """
    
    def __init__(
        self,
        static_system_prompt: str,
        enable_caching: bool = False,
        cache_ttl: Optional[Literal["1h"]] = None,
        max_breakpoints: int = 4
    ):
        """
        Args:
            static_system_prompt: The big prompt template (e.g., frontend_agent_prompt.txt)
            enable_caching: Whether to enable caching
            cache_ttl: Cache duration ("1h" = 1 hour, None = 5 minutes default)
            max_breakpoints: Max cache breakpoints allowed (Anthropic limit is 4)
        """
        self.static_prompt = static_system_prompt
        self.enable_caching = enable_caching
        self.cache_ttl = cache_ttl
        self.max_breakpoints = max_breakpoints
        self.breakpoints_used = 0
    
    # ========================================
    # MAIN METHOD - Builds static messages ONCE
    # ========================================
    def _build_static_messages(
        self,
        cacheable_inputs: Dict[str, Any],
        chat_history: Optional[List[Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Builds the static part of the message (called ONCE before iterations).
        
        This includes:
        1. System prompt with cache control (the big prompt.txt file)
        2. Any truly static data (usually empty for DeveloperCoderAgent)
        3. Chat history (doesn't change during iterations)
        
        Returns:
            List of message dicts that will be reused across iterations
        """
        messages = []
        self.breakpoints_used = 0
        
        # ========================================
        # SYSTEM MESSAGE (with cache control)
        # ========================================
        system_content_blocks = []
        
        # Add the static system prompt with cache control
        system_content_blocks.append(
            self._create_content_block(
                text=self.static_prompt,  # The full prompt template
                cache=True  # Always cache the prompt
            )
        )
        
        # Add any additional cacheable inputs (if provided)
        # For DeveloperCoderAgent, this is usually empty
        sorted_cacheable = self._prioritize_by_size(cacheable_inputs)
        for key, value in sorted_cacheable:
            if value:  # Skip empty values
                system_content_blocks.append(
                    self._create_content_block(
                        text=self._format_section(key, value),
                        cache=self.breakpoints_used < self.max_breakpoints
                    )
                )
        
        # Create the system message
        messages.append({
            "role": "system",
            "content": system_content_blocks
        })
        
        # ========================================
        # CHAT HISTORY (not cached)
        # ========================================
        if chat_history:
            messages.extend(chat_history)
        
        return messages
    
    # ========================================
    # MAIN METHOD - Combines static + dynamic each iteration
    # ========================================
    def _build_complete_messages(
        self,
        static_messages: List[Dict[str, Any]], #From build static messages
        dynamic_inputs: Dict[str, Any],
        scratchpad: Optional[List[Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Combines static messages (from _build_static_messages) with dynamic content.
        Called EVERY iteration with new dynamic_inputs. This is to build the final propmt for LLM.
        
        Args:
            static_messages: Pre-built messages (system prompt + chat history)
            dynamic_inputs: Variables that change each iteration:
                - task_instructions
                - task_context
                - project_dependencies
                - file_dependencies
                - contract
                - env_vars
                - completed_files
                - tool_call_summary
                - iteration_progress
            scratchpad: Tool results from previous iterations
            
        Returns:
            Complete message list ready for LLM
        """
        # Start with static messages (already built)
        messages = static_messages.copy()
        
        # ========================================
        # USER MESSAGE (dynamic content)
        # ========================================
        user_content = self._build_dynamic_content(dynamic_inputs)
        messages.append({
            "role": "user",
            "content": user_content
        })
        
        # ========================================
        # SCRATCHPAD (tool results)
        # ========================================
        if scratchpad:
            messages.extend(scratchpad)
        
        return messages
    
    # ========================================
    # HELPER METHODS
    # ========================================
    
    def _create_content_block(self, text: str, cache: bool) -> Dict[str, Any]:
        """Creates a content block with optional cache control."""
        block = {
            "type": "text",
            "text": text
        }
        
        # Add cache control if caching is enabled
        if cache and self.enable_caching and self.breakpoints_used < self.max_breakpoints:
            cache_control = {"type": "ephemeral"}
            if self.cache_ttl:
                cache_control["ttl"] = self.cache_ttl
            
            block["cache_control"] = cache_control
            self.breakpoints_used += 1
        
        return block
    
    def _prioritize_by_size(self, inputs: Dict[str, Any]) -> List[tuple[str, Any]]:
        """Sort inputs by size (largest first) to maximize cache efficiency."""
        return sorted(
            inputs.items(),
            key=lambda x: len(str(x[1])) if x[1] else 0,
            reverse=True
        )
    
    def _format_section(self, key: str, value: Any) -> str:
        """Format a section with XML-style tags."""
        return f"<{key}>\n{value}\n</{key}>"
    
    def _build_dynamic_content(self, inputs: Dict[str, Any]) -> str:
        """Combine all dynamic inputs into user message."""
        parts = []
        for key, value in inputs.items():
            if value:
                parts.append(self._format_section(key, value))
        return "\n\n".join(parts)
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get current cache configuration stats."""
        return {
            "caching_enabled": self.enable_caching,
            "breakpoints_used": self.breakpoints_used,
            "breakpoints_available": self.max_breakpoints - self.breakpoints_used,
            "cache_ttl": self.cache_ttl or "5min (default)"
        }