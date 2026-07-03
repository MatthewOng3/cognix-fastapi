"""
Example of how the integration workflow would work in practice.

This demonstrates the complete flow from user request to integration completion.
"""

import asyncio
from app.agent.developer.supervisor.agent import DeveloperSupervisorAgent
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.services.github.repo_manager import RepoManager


async def example_integration_workflow():
    """Example: User wants to build an Instagram clone"""
    
    # 1. User sends message: "Build me an Instagram clone"
    user_query = "Build me an Instagram clone with user authentication and photo uploads"
    
    # 2. Initialize supervisor agent
    tool_runtime_args: ToolRuntimeArgs = {
        "project_id": "proj_123",
        "user_id": "user_456",
        "repo_id": "repo_789",
        "repo_manager": RepoManager(project_id="proj_123", user_id="user_456", repo_id="repo_789")
    }
    
    supervisor = DeveloperSupervisorAgent(
        model="gpt-4",
        tool_runtime_args=tool_runtime_args
    )
    
    # 3. Run the supervisor agent
    response = await supervisor.run(user_query)
    
    # 4. Check if integration is required
    if not response.task_completed and "Integration required" in response.message:
        print("🔧 Integration Required!")
        print(f"Message: {response.message}")
        print(f"Goal: {response.goal}")
        print(f"Definition of Done: {response.definition_of_done}")
        
        # 5. At this point, the workflow is paused
        # The NextJS frontend would show the user integration setup UI
        # User would complete Supabase setup and provide credentials
        
        # 6. Once integration is complete, the workflow resumes
        # This would be triggered by the NextJS backend calling the Python API
        
        print("\n✅ Integration completed! Workflow can now resume...")
        
        # 7. Resume the workflow with integration credentials
        # This would happen automatically when the integration is completed
        
    else:
        print("✅ Workflow completed without integrations needed")
        print(f"Tasks: {response.tasks}")
        print(f"Message: {response.message}")


async def example_supabase_integration():
    """Example of how Supabase integration would work"""
    
    # 1. AI decides it needs a database
    integration_request = {
        "integration_type": "database",
        "service_name": "supabase",
        "required_credentials": ["project_url", "service_role_key"],
        "setup_instructions": """
        To set up Supabase:
        1. Go to https://supabase.com
        2. Create a new project
        3. Get your Project URL and Service Role Key
        4. Provide these credentials
        """
    }
    
    # 2. Integration request is sent to NextJS
    print("📤 Sending integration request to NextJS...")
    
    # 3. NextJS shows integration UI to user
    print("🖥️  NextJS shows Supabase setup UI to user")
    
    # 4. User completes setup and provides credentials
    user_credentials = {
        "project_url": "https://your-project.supabase.co",
        "service_role_key": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
    }
    
    # 5. NextJS validates and stores credentials
    print("✅ User provided Supabase credentials")
    
    # 6. NextJS notifies Python service that integration is complete
    print("📞 NextJS notifies Python service: integration complete")
    
    # 7. Python service resumes the workflow with Supabase credentials
    print("🔄 Python service resumes workflow with Supabase access")
    
    # 8. AI can now use Supabase tools to build the backend
    print("🏗️  AI builds Instagram backend using Supabase")


if __name__ == "__main__":
    print("🚀 Integration Workflow Example")
    print("=" * 50)
    
    # Run the example
    asyncio.run(example_integration_workflow())
    
    print("\n" + "=" * 50)
    print("🔧 Supabase Integration Example")
    print("=" * 50)
    
    asyncio.run(example_supabase_integration())



