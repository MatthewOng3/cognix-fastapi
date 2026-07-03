"""
API endpoints for handling integration workflow resumption.

This provides the interface between NextJS and the Python AI server
for resuming workflows after integration completion.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Dict, Any, Optional

from app.services.integrations.checkpoint_workflow_manager import checkpoint_workflow_manager
from app.services.integrations.integration_service import integration_service


router = APIRouter(prefix="/api/integrations", tags=["integrations"])


class IntegrationCompleteRequest(BaseModel):
    integration_id: str
    credentials: Dict[str, Any]


class WorkflowResumeRequest(BaseModel):
    thread_id: str
    integration_credentials: Dict[str, Any]


@router.post("/complete")
async def complete_integration(request: IntegrationCompleteRequest):
    """
    Complete an integration and resume the associated workflow.
    
    This endpoint is called by NextJS when a user completes integration setup.
    """
    try:
        # Mark integration as completed
        success = await integration_service.complete_integration(
            request.integration_id,
            request.credentials
        )
        
        if not success:
            raise HTTPException(
                status_code=404, 
                detail=f"Integration {request.integration_id} not found"
            )
        
        # Resume the associated workflow
        workflow_resumed = await checkpoint_workflow_manager.resume_workflow_after_integration(
            request.integration_id,
            request.credentials
        )
        
        if not workflow_resumed:
            raise HTTPException(
                status_code=500,
                detail="Failed to resume workflow"
            )
        
        return {
            "success": True,
            "message": "Integration completed and workflow resumed",
            "integration_id": request.integration_id
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to complete integration: {str(e)}"
        )


@router.get("/status/{integration_id}")
async def get_integration_status(integration_id: str):
    """Get the status of an integration"""
    try:
        integration = await integration_service.get_integration_status(integration_id)
        
        if not integration:
            raise HTTPException(
                status_code=404,
                detail=f"Integration {integration_id} not found"
            )
        
        return {
            "integration_id": integration_id,
            "status": integration.status.value,
            "created_at": integration.created_at.isoformat(),
            "expires_at": integration.expires_at.isoformat(),
            "error_message": integration.error_message
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get integration status: {str(e)}"
        )


@router.get("/workflow/{thread_id}")
async def get_workflow_state(thread_id: str):
    """Get the current state of a workflow"""
    try:
        state = await checkpoint_workflow_manager.get_workflow_state(thread_id)
        
        if not state:
            raise HTTPException(
                status_code=404,
                detail=f"Workflow {thread_id} not found"
            )
        
        return {
            "thread_id": thread_id,
            "state": state,
            "status": state.get("status", "UNKNOWN")
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get workflow state: {str(e)}"
        )


@router.post("/workflow/resume")
async def resume_workflow(request: WorkflowResumeRequest):
    """Manually resume a workflow with integration credentials"""
    try:
        success = await checkpoint_workflow_manager.resume_workflow_after_integration(
            request.thread_id,  # Using thread_id as integration_id for this endpoint
            request.integration_credentials
        )
        
        if not success:
            raise HTTPException(
                status_code=500,
                detail="Failed to resume workflow"
            )
        
        return {
            "success": True,
            "message": "Workflow resumed successfully",
            "thread_id": request.thread_id
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to resume workflow: {str(e)}"
        )


@router.post("/workflow/pause/{thread_id}")
async def pause_workflow(thread_id: str, integration_id: str):
    """Manually pause a workflow for integration"""
    try:
        success = await checkpoint_workflow_manager.pause_workflow_for_integration(
            thread_id,
            integration_id,
            "Manual pause for integration"
        )
        
        if not success:
            raise HTTPException(
                status_code=500,
                detail="Failed to pause workflow"
            )
        
        return {
            "success": True,
            "message": "Workflow paused for integration",
            "thread_id": thread_id,
            "integration_id": integration_id
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to pause workflow: {str(e)}"
        )



