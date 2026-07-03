from __future__ import annotations

import asyncio
from typing import Dict, Any, Optional
from dataclasses import dataclass
from datetime import datetime
import json

from app.agent.developer.supervisor.agent import DeveloperSupervisorAgent
from app.agent.developer.tools.utils import ToolRuntimeArgs


@dataclass
class PausedWorkflow:
    """Represents a paused workflow waiting for integration. Same schema as stored in db."""
    workflow_id: str
    project_id: str
    user_id: str
    integration_id: str #Points to a specific integration
    workflow_state: Dict[str, Any] #State to be stored from stopped workflow. 
    paused_at: datetime
    original_query: str


class WorkflowManager:
    """Manages paused workflows and their resumption"""
    
    def __init__(self):
        # In production, this would be a database
        self._paused_workflows: Dict[str, PausedWorkflow] = {}
        self._workflow_agents: Dict[str, DeveloperSupervisorAgent] = {}
    
    async def pause_workflow(
        self,
        workflow_id: str,
        project_id: str,
        user_id: str,
        integration_id: str,
        workflow_state: Dict[str, Any],
        original_query: str
    ) -> str:
        """Pause a workflow due to integration requirement"""
        
        paused_workflow = PausedWorkflow(
            workflow_id=workflow_id,
            project_id=project_id,
            user_id=user_id,
            integration_id=integration_id,
            workflow_state=workflow_state,
            paused_at=datetime.utcnow(),
            original_query=original_query
        )
        
        self._paused_workflows[workflow_id] = paused_workflow
        
        # Store the workflow state for resumption
        await self._store_workflow_state(workflow_id, workflow_state)
        
        return workflow_id
    
    async def resume_workflow(
        self,
        workflow_id: str,
        integration_credentials: Dict[str, Any]
    ) -> bool:
        """Resume a paused workflow with integration credentials"""
        
        if workflow_id not in self._paused_workflows:
            return False
        
        paused_workflow = self._paused_workflows[workflow_id]
        
        # Create new agent with integration credentials
        tool_runtime_args: ToolRuntimeArgs = {
            "project_id": paused_workflow.project_id,
            "user_id": paused_workflow.user_id,
            "repo_id": paused_workflow.workflow_state.get("repo_id"),
            "repo_manager": paused_workflow.workflow_state.get("repo_manager"),
            # Add integration credentials to runtime args
            "integration_credentials": integration_credentials
        }
        
        # Create new supervisor agent
        agent = DeveloperSupervisorAgent(
            model="your-model",  # Get from config
            tool_runtime_args=tool_runtime_args
        )
        
        # Restore workflow state
        agent.chat_history = paused_workflow.workflow_state.get("chat_history", [])
        
        # Resume the workflow
        try:
            result = await agent.run(paused_workflow.original_query)
            
            # Clean up paused workflow
            del self._paused_workflows[workflow_id]
            
            return True
        except Exception as e:
            print(f"Failed to resume workflow {workflow_id}: {e}")
            return False
    
    async def get_paused_workflow(self, workflow_id: str) -> Optional[PausedWorkflow]:
        """Get a paused workflow by ID"""
        return self._paused_workflows.get(workflow_id)
    
    async def _store_workflow_state(self, workflow_id: str, state: Dict[str, Any]):
        """Store workflow state for resumption"""
        # In production, this would store in a database
        # For now, we'll just log it
        print(f"Stored workflow state for {workflow_id}")
    
    async def cleanup_expired_workflows(self):
        """Clean up expired paused workflows"""
        current_time = datetime.utcnow()
        expired_workflows = []
        
        for workflow_id, workflow in self._paused_workflows.items():
            # Clean up workflows older than 24 hours
            if (current_time - workflow.paused_at).total_seconds() > 86400:
                expired_workflows.append(workflow_id)
        
        for workflow_id in expired_workflows:
            del self._paused_workflows[workflow_id]
            print(f"Cleaned up expired workflow: {workflow_id}")


# Global workflow manager instance
workflow_manager = WorkflowManager()
