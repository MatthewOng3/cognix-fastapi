"""
Testing utilities and examples for BaseToolAgent with mock LLM.

This module provides configuration helpers and example test cases for
testing agents without consuming API credits.
"""

from typing import Any, Dict, List
from unittest.mock import MagicMock, AsyncMock

from app.agent.base_tool_agent import BaseToolAgent
from mock_llm import (
    MockLLM,
    MockToolCall,
    create_file_creation_scenario,
    create_file_edit_scenario,
    create_supabase_migration_scenario,
    create_parallel_tool_scenario
)


# ============================================================================
# TEST MODE CONFIGURATION
# ============================================================================

class TestConfig:
    """
    Configuration for test mode.
    
    Usage:
        config = TestConfig(
            testing_mode=True,
            mock_tool_sequence=[
                [MockToolCall("file_exists", {"file_path": "test.tsx"})],
                [MockToolCall("final_answer", {"summary": "Done"})]
            ]
        )
    """
    
    def __init__(
        self,
        testing_mode: bool = False,
        mock_tool_sequence: List[List[MockToolCall]] = None,
        mock_tool_outputs: Dict[str, Any] = None
    ):
        """
        Initialize test configuration.
        
        Args:
            testing_mode: Enable/disable testing mode
            mock_tool_sequence: Predefined tool call sequence for mock LLM
            mock_tool_outputs: Override specific tool outputs (optional)
                Example: {"file_exists": "File exists", "read_file": "mock content"}
        """
        self.testing_mode = testing_mode
        self.mock_tool_sequence = mock_tool_sequence or []
        self.mock_tool_outputs = mock_tool_outputs or {}
    
    def is_testing(self) -> bool:
        """Check if testing mode is enabled"""
        return self.testing_mode
    
    def get_mock_llm(self) -> MockLLM:
        """Create and return configured mock LLM"""
        if not self.testing_mode:
            raise RuntimeError("Cannot create mock LLM when testing_mode is False")
        
        return MockLLM(self.mock_tool_sequence)


# ============================================================================
# MOCK TOOL RUNTIME ARGS
# ============================================================================

def create_mock_tool_runtime_args(
    project_id: str = "test_project",
    user_id: str = "test_user",
    thread_id: str = "test_thread",
    chat_session_id: str = "test_session"
) -> Dict[str, Any]:
    """
    Create mock tool runtime arguments for testing.
    
    Args:
        project_id: Test project ID
        user_id: Test user ID
        thread_id: Test thread ID
        chat_session_id: Test chat session ID
    
    Returns:
        Mock ToolRuntimeArgs dictionary
    """
    # Create mock streamer
    mock_streamer = MagicMock()
    mock_streamer.emit_stream_event = MagicMock()
    
    # Create mock repo manager
    mock_repo_manager = MagicMock()
    mock_repo_manager.file_exists = MagicMock(return_value=False)
    mock_repo_manager.directory_exists = MagicMock(return_value=True)
    mock_repo_manager.read_file = MagicMock(return_value="mock file content")
    mock_repo_manager.create_file = MagicMock(return_value=None)
    mock_repo_manager.edit_file = MagicMock(return_value=None)
    mock_repo_manager.lint_file = MagicMock(return_value=(True, "No issues", {}))
    
    return {
        "project_id": project_id,
        "user_id": user_id,
        "thread_id": thread_id,
        "chat_session_id": chat_session_id,
        "streamer": mock_streamer,
        "repo_manager": mock_repo_manager
    }


# ============================================================================
# EXAMPLE TEST CASES
# ============================================================================

class ExampleTestScenarios:
    """
    Example test scenarios for common agent workflows.
    
    These can be used as templates for writing actual tests.
    """
    
    @staticmethod
    def simple_file_creation():
        """Test scenario: Agent creates a single file"""
        return create_file_creation_scenario(
            file_path="src/components/Button.tsx",
            content='export const Button = () => <button>Click</button>;',
            purpose="Reusable button component",
            features=["ui-components"],
            keywords=["button", "component", "react"]
        )
    
    @staticmethod
    def file_edit_workflow():
        """Test scenario: Agent reads and edits a file"""
        return create_file_edit_scenario(
            file_path="src/app/page.tsx",
            new_content='export default function Home() { return <div>Updated</div>; }',
            purpose="Homepage component",
            features=["frontend"],
            keywords=["page", "home", "nextjs"]
        )
    
    @staticmethod
    def supabase_migration():
        """Test scenario: Agent creates Supabase migration"""
        return create_supabase_migration_scenario(
            migration_name="create_users_table",
            sql_content="""
                CREATE TABLE public.users (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    email TEXT UNIQUE NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
            """,
            purpose="Creates users table with email and timestamps",
            features=["database", "user-management"],
            keywords=["users", "table", "migration", "postgres"]
        )
    
    @staticmethod
    def parallel_operations():
        """Test scenario: Agent executes multiple tools in parallel"""
        return create_parallel_tool_scenario(
            tool_calls=[
                MockToolCall("file_exists", {"file_path": "src/app.tsx"}),
                MockToolCall("file_exists", {"file_path": "src/lib/utils.ts"}),
                MockToolCall("directory_exists", {"directory_path": "src/components"})
            ],
            final_summary="Verified all files and directories"
        )
    
    @staticmethod
    def multi_step_workflow():
        """Test scenario: Complex multi-step workflow"""
        return [
            # Step 1: Check if directory exists
            [MockToolCall("directory_exists", {"directory_path": "src/components"})],
            
            # Step 2: Search for existing files
            [MockToolCall("search_files", {"directory": "src/components", "extension": "tsx"})],
            
            # Step 3: Read an existing file
            [MockToolCall("read_file", {"file_path": "src/components/Header.tsx"})],
            
            # Step 4: Create new file based on pattern
            [MockToolCall("create_file", {
                "file_path": "src/components/Footer.tsx",
                "content": "export const Footer = () => <footer>Footer</footer>;",
                "purpose": "Footer component matching Header pattern",
                "features": ["ui-components"],
                "keywords": ["footer", "component"]
            })],
            
            # Step 5: Final answer
            [MockToolCall("final_answer", {"summary": "Created Footer component"})]
        ]
    
    @staticmethod
    def error_then_recovery():
        """Test scenario: Tool fails, agent recovers"""
        return [
            # Try to edit non-existent file (will fail)
            [MockToolCall("edit_file", {
                "file_path": "src/missing.tsx",
                "content": "content",
                "purpose": "test",
                "features": ["test"],
                "keywords": ["test"]
            })],
            
            # Agent realizes mistake, creates file instead
            [MockToolCall("create_file", {
                "file_path": "src/missing.tsx",
                "content": "content",
                "purpose": "test",
                "features": ["test"],
                "keywords": ["test"]
            })],
            
            # Success
            [MockToolCall("final_answer", {"summary": "Created file after error"})]
        ]


# ============================================================================
# INTEGRATION WITH EXISTING BASETOOLAGENT
# ============================================================================

def enable_testing_mode(
    agent: 'BaseToolAgent',
    test_config: TestConfig
) -> 'BaseToolAgent':
    """
    Enable testing mode on an existing agent instance.
    
    Args:
        agent: BaseToolAgent instance
        test_config: Test configuration with mock tool sequence
    
    Returns:
        Modified agent with mock LLM
    
    Usage:
        agent = BaseToolAgent(...)
        test_agent = enable_testing_mode(agent, test_config)
        result = await test_agent.arun_agent({"input": "test"})
    """
    if test_config.is_testing():
        agent.llm = test_config.get_mock_llm()
    
    return agent


# ============================================================================
# USAGE EXAMPLES IN COMMENTS
# ============================================================================

"""
EXAMPLE 1: Quick test with predefined scenario
-----------------------------------------------

from testing_utils import TestConfig, ExampleTestScenarios, enable_testing_mode

# Create test config
config = TestConfig(
    testing_mode=True,
    mock_tool_sequence=ExampleTestScenarios.simple_file_creation()
)

# Create agent
agent = BaseToolAgent(...)

# Enable testing
agent = enable_testing_mode(agent, config)

# Run without consuming credits
result = await agent.arun_agent({"input": "Create button"})


EXAMPLE 2: Custom test scenario
--------------------------------

from testing_utils import TestConfig, MockToolCall

# Define custom scenario
custom_scenario = [
    [MockToolCall("search_codebase", {"query": "authentication", "k": 5})],
    [MockToolCall("read_file", {"file_path": "src/auth/login.tsx"})],
    [MockToolCall("edit_file", {
        "file_path": "src/auth/login.tsx",
        "content": "updated content",
        "purpose": "Login form",
        "features": ["auth"],
        "keywords": ["login"]
    })],
    [MockToolCall("final_answer", {"summary": "Updated login form"})]
]

config = TestConfig(testing_mode=True, mock_tool_sequence=custom_scenario)
agent = enable_testing_mode(BaseToolAgent(...), config)
result = await agent.arun_agent({"input": "Update login"})


EXAMPLE 3: pytest test
-----------------------

@pytest.mark.asyncio
async def test_my_agent_workflow():
    # Setup
    config = TestConfig(
        testing_mode=True,
        mock_tool_sequence=[
            [MockToolCall("file_exists", {"file_path": "test.tsx"})],
            [MockToolCall("final_answer", {"summary": "Done"})]
        ]
    )
    
    # Create and configure agent
    agent = create_my_agent()
    agent = enable_testing_mode(agent, config)
    
    # Run
    result = await agent.arun_agent({"input": "test input"})
    
    # Assert
    assert result["summary"] == "Done"
    assert agent.llm.current_iteration == 2
"""