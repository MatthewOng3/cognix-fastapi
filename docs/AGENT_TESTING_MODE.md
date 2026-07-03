"""
QUICK REFERENCE: Testing Mode for BaseToolAgent

This guide provides quick copy-paste examples for common testing scenarios.
"""

# ============================================================================
# BASIC SETUP
# ============================================================================

"""
1. Add to BaseToolAgent.__init__():

    testing_mode: bool = False,
    mock_tool_sequence: Optional[List[List[dict]]] = None,
    mock_tool_outputs: Optional[dict[str, Any]] = None,

2. Initialize mock LLM in __init__:

    if testing_mode:
        from mock_llm import MockLLM, MockToolCall
        
        converted_sequence = []
        for iteration_calls in mock_tool_sequence:
            iteration = []
            for call_dict in iteration_calls:
                iteration.append(MockToolCall(
                    tool_name=call_dict["name"],
                    args=call_dict["args"]
                ))
            converted_sequence.append(iteration)
        
        self.llm = MockLLM(converted_sequence)
        print(f"[{self.name}] ⚠️  TESTING MODE ENABLED")
    else:
        self.llm = get_openrouter_llm(self.model)
"""

# ============================================================================
# EXAMPLE 1: Simple Test (2 iterations)
# ============================================================================

EXAMPLE_SIMPLE = """
# Test: Check if file exists, then answer

mock_tool_sequence = [
    [{"name": "file_exists", "args": {"file_path": "test.tsx"}}],
    [{"name": "final_answer", "args": {"summary": "File checked"}}]
]

agent = BaseToolAgent(
    ...,  # your normal args
    testing_mode=True,
    mock_tool_sequence=mock_tool_sequence
)

result = await agent.arun_agent({"input": "Check test.tsx"})
# No credits consumed!
"""

# ============================================================================
# EXAMPLE 2: File Creation Workflow
# ============================================================================

EXAMPLE_FILE_CREATION = """
# Test: Complete file creation workflow

mock_tool_sequence = [
    # Check if exists
    [{"name": "file_exists", "args": {"file_path": "src/Button.tsx"}}],
    
    # Create file
    [{"name": "create_file", "args": {
        "file_path": "src/Button.tsx",
        "content": "export const Button = () => <button>Click</button>;",
        "purpose": "Reusable button component",
        "features": ["ui-components"],
        "keywords": ["button", "react"]
    }}],
    
    # Final answer
    [{"name": "final_answer", "args": {"summary": "Created Button.tsx"}}]
]

agent = BaseToolAgent(
    ...,
    testing_mode=True,
    mock_tool_sequence=mock_tool_sequence
)

result = await agent.arun_agent({"input": "Create a button component"})
"""

# ============================================================================
# EXAMPLE 3: Parallel Tool Execution
# ============================================================================

EXAMPLE_PARALLEL = """
# Test: Multiple tools executed in parallel

mock_tool_sequence = [
    # All these run in parallel
    [
        {"name": "file_exists", "args": {"file_path": "file1.tsx"}},
        {"name": "file_exists", "args": {"file_path": "file2.tsx"}},
        {"name": "file_exists", "args": {"file_path": "file3.tsx"}}
    ],
    
    # Final answer
    [{"name": "final_answer", "args": {"summary": "Checked 3 files"}}]
]

agent = BaseToolAgent(..., testing_mode=True, mock_tool_sequence=mock_tool_sequence)
result = await agent.arun_agent({"input": "Check multiple files"})
"""

# ============================================================================
# EXAMPLE 4: Override Tool Outputs
# ============================================================================

EXAMPLE_MOCK_OUTPUTS = """
# Test: Override specific tool outputs for more control

mock_tool_sequence = [
    [{"name": "file_exists", "args": {"file_path": "test.tsx"}}],
    [{"name": "read_file", "args": {"file_path": "test.tsx"}}],
    [{"name": "final_answer", "args": {"summary": "Done"}}]
]

# Override what specific tools return
mock_tool_outputs = {
    "file_exists": "File 'test.tsx' exists in the repository.",
    "read_file": "const App = () => <div>Custom Mock Content</div>;"
}

agent = BaseToolAgent(
    ...,
    testing_mode=True,
    mock_tool_sequence=mock_tool_sequence,
    mock_tool_outputs=mock_tool_outputs  # ← Custom outputs
)

result = await agent.arun_agent({"input": "Read test.tsx"})
"""

# ============================================================================
# EXAMPLE 5: Supabase Migration Test
# ============================================================================

EXAMPLE_SUPABASE = """
# Test: Supabase migration creation

mock_tool_sequence = [
    [{"name": "check_supabase_status", "args": {}}],
    [{"name": "create_supabase_migration", "args": {
        "migration_name": "create_users_table",
        "sql_content": "CREATE TABLE users (id UUID PRIMARY KEY);",
        "purpose": "Creates users table with ID",
        "features": ["database", "users"],
        "keywords": ["users", "table", "migration", "postgres"]
    }}],
    [{"name": "final_answer", "args": {"summary": "Migration created"}}]
]

agent = BaseToolAgent(..., testing_mode=True, mock_tool_sequence=mock_tool_sequence)
result = await agent.arun_agent({"input": "Create users migration"})
"""

# ============================================================================
# EXAMPLE 6: Complex Multi-Step Workflow
# ============================================================================

EXAMPLE_COMPLEX = """
# Test: Complex workflow with search, read, edit

mock_tool_sequence = [
    # Step 1: Search
    [{"name": "search_codebase", "args": {"query": "authentication", "k": 5}}],
    
    # Step 2: Read files
    [{"name": "read_file", "args": {"file_path": "src/auth/login.tsx"}}],
    
    # Step 3: Edit file
    [{"name": "edit_file", "args": {
        "file_path": "src/auth/login.tsx",
        "content": "// Updated auth logic",
        "purpose": "Login form with OAuth",
        "features": ["authentication", "oauth"],
        "keywords": ["login", "auth", "oauth"]
    }}],
    
    # Step 4: Create new file
    [{"name": "create_file", "args": {
        "file_path": "src/auth/logout.tsx",
        "content": "// Logout logic",
        "purpose": "Logout component",
        "features": ["authentication"],
        "keywords": ["logout", "auth"]
    }}],
    
    # Step 5: Final answer
    [{"name": "final_answer", "args": {"summary": "Updated auth system"}}]
]

agent = BaseToolAgent(..., testing_mode=True, mock_tool_sequence=mock_tool_sequence)
result = await agent.arun_agent({"input": "Update authentication system"})
"""

# ============================================================================
# PYTEST INTEGRATION
# ============================================================================

PYTEST_EXAMPLE = """
import pytest

@pytest.mark.asyncio
async def test_agent_creates_file():
    '''Test that agent successfully creates a file'''
    
    # Define test scenario
    mock_tool_sequence = [
        [{"name": "file_exists", "args": {"file_path": "test.tsx"}}],
        [{"name": "create_file", "args": {
            "file_path": "test.tsx",
            "content": "test content",
            "purpose": "Test file",
            "features": ["test"],
            "keywords": ["test"]
        }}],
        [{"name": "final_answer", "args": {"summary": "File created"}}]
    ]
    
    # Create agent
    agent = create_test_agent(
        testing_mode=True,
        mock_tool_sequence=mock_tool_sequence
    )
    
    # Run agent
    result = await agent.arun_agent({"input": "Create test.tsx"})
    
    # Assertions
    assert result is not None
    assert "summary" in result
    assert "created" in result["summary"].lower()
    assert agent.count == 3  # Verify iteration count

@pytest.mark.asyncio
async def test_agent_handles_parallel_tools():
    '''Test that agent can execute multiple tools in parallel'''
    
    mock_tool_sequence = [
        [
            {"name": "tool_1", "args": {...}},
            {"name": "tool_2", "args": {...}},
            {"name": "tool_3", "args": {...}}
        ],
        [{"name": "final_answer", "args": {"summary": "Done"}}]
    ]
    
    agent = create_test_agent(testing_mode=True, mock_tool_sequence=mock_tool_sequence)
    result = await agent.arun_agent({"input": "test"})
    
    assert len(agent.tool_call_history) == 4  # 3 tools + final_answer
"""

# ============================================================================
# DEBUGGING TIPS
# ============================================================================

DEBUGGING_TIPS = """
COMMON ISSUES AND SOLUTIONS:

1. "Mock LLM exceeded predefined sequence"
   Problem: Agent didn't stop when expected
   Solution: Check your final_answer tool call is in the sequence

2. Agent uses more/fewer iterations than expected
   Problem: Tool sequence doesn't match agent logic
   Solution: Run agent normally first, observe actual tool calls, then create test

3. Tool outputs don't match expectations
   Problem: Need custom tool behavior
   Solution: Use mock_tool_outputs parameter to override specific tool returns

4. Credits still being consumed
   Problem: testing_mode not enabled
   Solution: Verify testing_mode=True and check logs for "TESTING MODE ENABLED"

5. Import errors
   Problem: mock_llm.py not found
   Solution: Ensure mock_llm.py is in your Python path

VERIFICATION CHECKLIST:
✅ testing_mode=True in agent initialization
✅ mock_tool_sequence provided with all iterations
✅ Final iteration contains final_answer tool call
✅ Tool names match actual tool names exactly
✅ Tool args match expected parameter names
✅ Console shows "🧪 TESTING MODE ENABLED" message
"""

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

HELPER_FUNCTIONS = """
# Quick helper to generate mock sequences from actual runs

def record_actual_tool_calls(agent):
    '''Record actual tool calls for creating test sequences'''
    original_execute = agent.aexecute_tool
    recorded_calls = []
    
    async def recording_execute(tool_call):
        recorded_calls.append({
            "name": tool_call["name"],
            "args": tool_call["args"]
        })
        return await original_execute(tool_call)
    
    agent.aexecute_tool = recording_execute
    
    # After agent runs, get recorded_calls
    return recorded_calls

# Usage:
# 1. Run agent normally: result = await agent.arun_agent({...})
# 2. Get recorded calls: calls = record_actual_tool_calls(agent)
# 3. Use calls as your mock_tool_sequence for testing
"""

# ============================================================================
# SUMMARY
# ============================================================================

SUMMARY = """
KEY POINTS:

1. Enable Testing Mode:
   agent = BaseToolAgent(..., testing_mode=True, mock_tool_sequence=[...])

2. No Credits Consumed:
   Testing mode uses MockLLM instead of real API calls

3. Define Tool Sequences:
   Each list = one iteration
   Each dict = one tool call in that iteration

4. Verify Behavior:
   Check agent.count, agent.tool_call_history, result

5. Optional Overrides:
   Use mock_tool_outputs to customize specific tool returns

QUICK TEST TEMPLATE:
--------------------
mock_tool_sequence = [
    [{"name": "tool_name", "args": {...}}],
    [{"name": "final_answer", "args": {"summary": "Done"}}]
]

agent = BaseToolAgent(
    ...,
    testing_mode=True,
    mock_tool_sequence=mock_tool_sequence
)

result = await agent.arun_agent({"input": "test input"})
assert result["summary"] == "Done"

That's it! Test without worrying about costs. 🎉
"""
