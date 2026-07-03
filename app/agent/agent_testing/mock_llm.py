"""
Mock LLM module for testing BaseToolAgent without consuming credits.

This module provides a mock LLM that returns predefined tool calls instead of
making actual API calls, enabling comprehensive testing of agent behavior.
"""

from typing import Any, Dict, List, Optional
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from uuid import uuid4


class MockToolCall:
    """Represents a mock tool call configuration"""
    
    def __init__(self, tool_name: str, args: Dict[str, Any], call_id: Optional[str] = None):
        self.tool_name = tool_name
        self.args = args
        self.call_id = call_id or f"mock_call_{uuid4().hex[:8]}"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to LangChain tool call format"""
        return {
            "id": self.call_id,
            "name": self.tool_name,
            "args": self.args
        }


class MockLLMResponse:
    """Mock LLM response with usage metadata"""
    
    def __init__(
        self, 
        tool_calls: List[MockToolCall],
        response_id: Optional[str] = None,
        input_tokens: int = 100,
        output_tokens: int = 50
    ):
        self.id = response_id or f"mock_msg_{uuid4().hex[:8]}"
        self.tool_calls = [tc.to_dict() for tc in tool_calls]
        self.usage_metadata = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens
        }
        self.content = ""  # Empty content for tool-only responses
    
    def to_ai_message(self) -> AIMessage:
        """Convert to LangChain AIMessage format"""
        return AIMessage(
            content=self.content,
            id=self.id,
            tool_calls=self.tool_calls,
            usage_metadata=self.usage_metadata
        )


class MockLLM:
    """
    Mock LLM that returns predefined tool call sequences for testing.
    
    Usage:
        # Define test scenario
        mock_calls = [
            [MockToolCall("file_exists", {"file_path": "src/app.tsx"})],
            [MockToolCall("read_file", {"file_path": "src/app.tsx"})],
            [MockToolCall("final_answer", {"summary": "Task completed"})]
        ]
        
        # Create mock LLM
        mock_llm = MockLLM(mock_calls)
        
        # Use in agent (replaces real LLM)
        agent.llm = mock_llm
    """
    
    def __init__(
        self, 
        tool_call_sequence: List[List[MockToolCall]],
        default_input_tokens: int = 100,
        default_output_tokens: int = 50
    ):
        """
        Initialize mock LLM with predefined tool call sequence.
        
        Args:
            tool_call_sequence: List of tool call groups (one group per iteration)
                Example: [
                    [MockToolCall("file_exists", {"file_path": "test.tsx"})],
                    [MockToolCall("create_file", {"file_path": "test.tsx", "content": "..."}]],
                    [MockToolCall("final_answer", {"summary": "Done"})]
                ]
            default_input_tokens: Mock token count for input
            default_output_tokens: Mock token count for output
        """
        self.tool_call_sequence = tool_call_sequence
        self.current_iteration = 0
        self.default_input_tokens = default_input_tokens
        self.default_output_tokens = default_output_tokens
        self.call_history: List[Dict[str, Any]] = []
    
    def bind_tools(self, tools: List[Any], tool_choice: str = "any") -> 'MockLLM':
        """Mock bind_tools method (returns self for chaining)"""
        self.bound_tools = tools
        self.tool_choice = tool_choice
        return self
    
    async def ainvoke(self, input_data: Dict[str, Any], config: Optional[RunnableConfig] = None) -> AIMessage:
        """
        Mock async invoke that returns predefined tool calls.
        
        Args:
            input_data: Agent input (recorded for testing verification)
            config: Runtime config (unused in mock)
        
        Returns:
            AIMessage with predefined tool calls
        """
        # Record the call for test verification
        self.call_history.append({
            "iteration": self.current_iteration,
            "input": input_data
        })
        
        # Check if we've exceeded the sequence
        if self.current_iteration >= len(self.tool_call_sequence):
            raise RuntimeError(
                f"Mock LLM exceeded predefined sequence (iteration {self.current_iteration}, "
                f"max {len(self.tool_call_sequence)}). This likely means the agent didn't "
                f"stop when expected. Check your final_answer tool call."
            )
        
        # Get tool calls for this iteration
        tool_calls_for_iteration = self.tool_call_sequence[self.current_iteration]
        self.current_iteration += 1
        
        # Create and return mock response
        response = MockLLMResponse(
            tool_calls=tool_calls_for_iteration,
            input_tokens=self.default_input_tokens,
            output_tokens=self.default_output_tokens
        )
        
        return response.to_ai_message()
    
    def invoke(self, input_data: Dict[str, Any], config: Optional[RunnableConfig] = None) -> AIMessage:
        """Sync version (not typically used, but included for completeness)"""
        import asyncio
        return asyncio.run(self.ainvoke(input_data, config))
    
    def reset(self):
        """Reset the mock LLM for reuse in multiple tests"""
        self.current_iteration = 0
        self.call_history.clear()
    
    def get_call_history(self) -> List[Dict[str, Any]]:
        """Get history of all calls made during testing"""
        return self.call_history


# ============================================================================
# HELPER FUNCTIONS FOR COMMON TEST SCENARIOS
# ============================================================================

def create_file_creation_scenario(
    file_path: str, 
    content: str,
    purpose: str = "Test file",
    features: List[str] = None,
    keywords: List[str] = None
) -> List[List[MockToolCall]]:
    """
    Create a test scenario for file creation workflow.
    
    Returns:
        Tool call sequence: check exists -> create file -> final answer
    """
    return [
        [MockToolCall("file_exists", {"file_path": file_path})],
        [MockToolCall("create_file", {
            "file_path": file_path,
            "content": content,
            "purpose": purpose,
            "features": features or ["test"],
            "keywords": keywords or ["test"]
        })],
        [MockToolCall("final_answer", {"summary": f"Created {file_path} successfully"})]
    ]


def create_file_edit_scenario(
    file_path: str,
    new_content: str,
    purpose: str = "Test file",
    features: List[str] = None,
    keywords: List[str] = None
) -> List[List[MockToolCall]]:
    """
    Create a test scenario for file editing workflow.
    
    Returns:
        Tool call sequence: check exists -> read file -> edit file -> final answer
    """
    return [
        [MockToolCall("file_exists", {"file_path": file_path})],
        [MockToolCall("read_file", {"file_path": file_path})],
        [MockToolCall("edit_file", {
            "file_path": file_path,
            "content": new_content,
            "purpose": purpose,
            "features": features or ["test"],
            "keywords": keywords or ["test"]
        })],
        [MockToolCall("final_answer", {"summary": f"Edited {file_path} successfully"})]
    ]


def create_supabase_migration_scenario(
    migration_name: str,
    sql_content: str,
    purpose: str = "Test migration",
    features: List[str] = None,
    keywords: List[str] = None
) -> List[List[MockToolCall]]:
    """
    Create a test scenario for Supabase migration creation.
    
    Returns:
        Tool call sequence: check status -> create migration -> final answer
    """
    return [
        [MockToolCall("create_supabase_migration", {
            "migration_name": migration_name,
            "sql_content": sql_content,
            "purpose": purpose,
            "features": features or ["database"],
            "keywords": keywords or ["migration", "sql"]
        })],
        [MockToolCall("final_answer", {"summary": f"Created migration {migration_name}"})]
    ]


def create_parallel_tool_scenario(
    tool_calls: List[MockToolCall],
    final_summary: str = "All operations completed"
) -> List[List[MockToolCall]]:
    """
    Create a test scenario for parallel tool execution.
    
    Args:
        tool_calls: List of tool calls to execute in parallel
        final_summary: Final answer summary
    
    Returns:
        Tool call sequence: [all tools in parallel] -> final answer
    """
    return [
        tool_calls,  # All executed in parallel
        [MockToolCall("final_answer", {"summary": final_summary})]
    ]


def create_error_recovery_scenario(
    failing_tool: str,
    failing_args: Dict[str, Any],
    recovery_tool: str,
    recovery_args: Dict[str, Any]
) -> List[List[MockToolCall]]:
    """
    Create a test scenario for error handling and recovery.
    
    Returns:
        Tool call sequence: failing tool -> recovery tool -> final answer
    """
    return [
        [MockToolCall(failing_tool, failing_args)],
        [MockToolCall(recovery_tool, recovery_args)],
        [MockToolCall("final_answer", {"summary": "Recovered from error"})]
    ]