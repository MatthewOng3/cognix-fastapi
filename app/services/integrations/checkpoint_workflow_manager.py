from __future__ import annotations

import asyncio
from typing import Dict, Any, Optional, List
from datetime import datetime
import json

from langgraph.checkpoint import SqliteSaver
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode

from app.agent.types import AgentState
from app.agent.developer.supervisor.agent import DeveloperSupervisorAgent
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.services.integrations.integration_service import integration_service


class CheckpointWorkflowManager:
    """Manages workflows with LangGraph checkpoints for proper pause/resume"""
    
    def __init__(self, checkpoint_path: str = "workflows.db"):
        # Initialize checkpoint saver
        self.checkpointer = SqliteSaver.from_conn_string(checkpoint_path)
        self._workflows: Dict[str, StateGraph] = {}
        self._integration_workflows: Dict[str, str] = {}  # integration_id -> workflow_id mapping
    
    def create_workflow_with_checkpoints(
        self, 
        workflow_id: str, 
        tool_runtime_args: ToolRuntimeArgs
    ) -> StateGraph:
        """Create a workflow with checkpoint support"""
        
        # Create the workflow graph
        workflow = StateGraph(AgentState)
        
        # Add nodes
        supervisor_agent = DeveloperSupervisorAgent(
            model="gpt-4",  # Get from config
            tool_runtime_args=tool_runtime_args
        )
        
        workflow.add_node("supervisor", supervisor_agent.run)
        workflow.add_node("integration_pause", self._integration_pause_node)
        workflow.add_node("integration_resume", self._integration_resume_node)
        
        # Add edges
        workflow.add_edge(START, "supervisor")
        workflow.add_conditional_edges(
            "supervisor", 
            self._should_pause_for_integration,
            {
                "pause": "integration_pause",
                "continue": END,
                "resume": "integration_resume"
            }
        )
        workflow.add_edge("integration_pause", END)  # Pause here
        workflow.add_edge("integration_resume", "supervisor")  # Resume from supervisor
        
        # Compile with checkpointer
        compiled_workflow = workflow.compile(checkpointer=self.checkpointer)
        self._workflows[workflow_id] = compiled_workflow
        
        return compiled_workflow
    
    async def start_workflow(
        self, 
        workflow_id: str, 
        initial_state: AgentState,
        config: Optional[Dict[str, Any]] = None
    ) -> str:
        """Start a workflow and return the thread ID"""
        
        if workflow_id not in self._workflows:
            raise ValueError(f"Workflow {workflow_id} not found")
        
        workflow = self._workflows[workflow_id]
        
        # Create a new thread for this workflow execution
        thread_config = {
            "configurable": {
                "thread_id": f"{workflow_id}_{datetime.utcnow().timestamp()}",
                **(config or {})
            }
        }
        
        # Start the workflow
        result = await workflow.ainvoke(initial_state, config=thread_config)
        
        return thread_config["configurable"]["thread_id"]
    
    async def pause_workflow_for_integration(
        self, 
        thread_id: str, 
        integration_id: str,
        pause_reason: str = "Integration required"
    ) -> bool:
        """Pause a workflow for integration setup"""
        
        try:
            # Store the integration mapping
            self._integration_workflows[integration_id] = thread_id
            
            # The workflow will naturally pause at the integration_pause node
            # We just need to mark it as paused in our tracking
            print(f"Workflow {thread_id} paused for integration {integration_id}")
            return True
            
        except Exception as e:
            print(f"Failed to pause workflow {thread_id}: {e}")
            return False
    
    async def resume_workflow_after_integration(
        self, 
        integration_id: str,
        integration_credentials: Dict[str, Any]
    ) -> bool:
        """Resume a workflow after integration is completed"""
        
        if integration_id not in self._integration_workflows:
            print(f"No paused workflow found for integration {integration_id}")
            return False
        
        thread_id = self._integration_workflows[integration_id]
        
        try:
            # Find the workflow that was paused
            workflow_id = thread_id.split("_")[0]  # Extract workflow ID from thread ID
            workflow = self._workflows[workflow_id]
            
            # Update the state with integration credentials
            config = {"configurable": {"thread_id": thread_id}}
            
            # Get current state
            current_state = await workflow.aget_state(config)
            
            # Add integration credentials to the state
            updated_state = current_state.values.copy()
            updated_state["integration_credentials"] = integration_credentials
            updated_state["integration_completed"] = True
            
            # Update the state
            await workflow.aupdate_state(config, updated_state)
            
            # Continue the workflow from the integration_resume node
            result = await workflow.ainvoke(
                None,  # No new input needed
                config=config
            )
            
            # Clean up the mapping
            del self._integration_workflows[integration_id]
            
            print(f"Workflow {thread_id} resumed successfully")
            return True
            
        except Exception as e:
            print(f"Failed to resume workflow {thread_id}: {e}")
            return False
    
    def _should_pause_for_integration(self, state: AgentState) -> str:
        """Determine if workflow should pause for integration"""
        
        # Check if integration is required
        if state.get("integration_required"):
            return "pause"
        
        # Check if integration was just completed
        if state.get("integration_completed"):
            return "resume"
        
        # Check if workflow is complete
        if state.get("status") == "COMPLETED":
            return "continue"
        
        return "continue"
    
    async def _integration_pause_node(self, state: AgentState) -> AgentState:
        """Node that handles pausing for integration"""
        
        integration_id = state.get("integration_id")
        if integration_id:
            # Notify NextJS about the integration requirement
            await integration_service._notify_nextjs_backend({
                "integration_id": integration_id,
                "project_id": state.get("project_id"),
                "user_id": state.get("user_id"),
                "status": "paused"
            })
        
        # Update state to indicate pause
        state["status"] = "PAUSED_FOR_INTEGRATION"
        state["pause_reason"] = "Integration setup required"
        
        return state
    
    async def _integration_resume_node(self, state: AgentState) -> AgentState:
        """Node that handles resuming after integration"""
        
        # Clear integration flags
        state["integration_required"] = False
        state["integration_completed"] = False
        state["status"] = "RESUMED"
        
        return state
    
    async def get_workflow_state(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """Get the current state of a workflow"""
        
        try:
            # Find the workflow
            workflow_id = thread_id.split("_")[0]
            workflow = self._workflows[workflow_id]
            
            config = {"configurable": {"thread_id": thread_id}}
            state = await workflow.aget_state(config)
            
            return state.values if state else None
            
        except Exception as e:
            print(f"Failed to get workflow state: {e}")
            return None


# Global checkpoint workflow manager
checkpoint_workflow_manager = CheckpointWorkflowManager()
