"""
Example of how to use LangGraph checkpoints for workflow pausing/resuming.

This demonstrates the proper way to pause and resume workflows using checkpoints.
"""

import asyncio
from app.services.integrations.checkpoint_workflow_manager import checkpoint_workflow_manager
from app.agent.types import AgentState
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.services.github.repo_manager import RepoManager


async def example_checkpoint_workflow():
    """Example of using checkpoints for integration workflows"""
    
    # 1. Create workflow with checkpoints
    tool_runtime_args: ToolRuntimeArgs = {
        "project_id": "proj_123",
        "user_id": "user_456", 
        "repo_id": "repo_789",
        "repo_manager": RepoManager(project_id="proj_123", user_id="user_456", repo_id="repo_789")
    }
    
    workflow_id = "instagram_clone_workflow"
    workflow = checkpoint_workflow_manager.create_workflow_with_checkpoints(
        workflow_id, 
        tool_runtime_args
    )
    
    # 2. Start the workflow
    initial_state: AgentState = {
        "messages": [],
        "chat_session_id": "session_123",
        "user_id": "user_456",
        "user_message": None,  # Will be set by the workflow
        "supervisor_agent": None,
        "coder_agent": None,
        "project_id": "proj_123",
        "memory_summary": "",
        "status": "SUPERVISOR"
    }
    
    thread_id = await checkpoint_workflow_manager.start_workflow(
        workflow_id,
        initial_state
    )
    
    print(f"🚀 Workflow started with thread ID: {thread_id}")
    
    # 3. The workflow will run and potentially pause for integration
    # When the AI decides it needs Supabase, it will call request_integration()
    # This will trigger the checkpoint system to pause the workflow
    
    # 4. Check workflow state
    state = await checkpoint_workflow_manager.get_workflow_state(thread_id)
    print(f"📊 Current workflow state: {state}")
    
    # 5. If integration is required, the workflow will be paused
    if state and state.get("status") == "PAUSED_FOR_INTEGRATION":
        print("⏸️  Workflow paused for integration")
        
        # 6. User completes integration setup in NextJS
        # NextJS calls the Python API to resume the workflow
        
        # 7. Resume workflow with integration credentials
        integration_credentials = {
            "supabase_url": "https://your-project.supabase.co",
            "supabase_key": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
        }
        
        success = await checkpoint_workflow_manager.resume_workflow_after_integration(
            integration_id="integration_123",
            integration_credentials=integration_credentials
        )
        
        if success:
            print("✅ Workflow resumed successfully with Supabase credentials")
        else:
            print("❌ Failed to resume workflow")
    
    # 8. Check final state
    final_state = await checkpoint_workflow_manager.get_workflow_state(thread_id)
    print(f"🏁 Final workflow state: {final_state}")


async def example_workflow_lifecycle():
    """Example showing the complete workflow lifecycle"""
    
    print("🔄 Workflow Lifecycle Example")
    print("=" * 50)
    
    # Step 1: User requests Instagram clone
    print("1. 👤 User: 'Build me an Instagram clone'")
    
    # Step 2: AI analyzes and decides it needs Supabase
    print("2. 🤖 AI: 'I need a database. Requesting Supabase integration...'")
    
    # Step 3: Workflow pauses at checkpoint
    print("3. ⏸️  Workflow pauses at checkpoint")
    
    # Step 4: NextJS shows integration UI
    print("4. 🖥️  NextJS: Shows Supabase setup UI to user")
    
    # Step 5: User completes setup
    print("5. 👤 User: Provides Supabase credentials")
    
    # Step 6: NextJS validates and notifies Python
    print("6. ✅ NextJS: Validates credentials and notifies Python")
    
    # Step 7: Python resumes workflow
    print("7. 🔄 Python: Resumes workflow with Supabase access")
    
    # Step 8: AI continues building
    print("8. 🏗️  AI: Continues building Instagram clone with Supabase")
    
    print("=" * 50)
    print("✅ Workflow completed successfully!")


if __name__ == "__main__":
    print("🚀 LangGraph Checkpoint Integration Example")
    print("=" * 60)
    
    # Run the checkpoint example
    asyncio.run(example_checkpoint_workflow())
    
    print("\n" + "=" * 60)
    print("🔄 Workflow Lifecycle Example")
    print("=" * 60)
    
    # Run the lifecycle example
    asyncio.run(example_workflow_lifecycle())



