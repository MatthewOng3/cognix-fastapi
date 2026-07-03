from datetime import datetime, timezone
from math import prod
from typing import Optional
import uuid
from fastapi import APIRouter, HTTPException
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, field_validator
from starlette.responses import JSONResponse

from app.agent.builder.config import REASONING_LLM_MODEL
from app.agent.env_vars import get_user_project_envs
from app.agent.planner.planner_agent_graph import PlannerAgentGraph
 
from app.database.operations import DatabaseOperations
from app.database.schemas import MessageRole, UserProductionDeploymentHistory
from app.models.chat import ChatUserMessageRequest
from app.util.logger import AppLogger
from app.util.types.api import ApiResponse
from app.services.github.repo_manager import RepoManager

router = APIRouter()
class Deploy(BaseModel):
    url: str
    last_deployed_at: str


class DeployRequest(BaseModel):
    """:Description:
    Request model for chat interactions with Builder AI. Defines what we should receive in the request body.
    
    """
    project_id: str
    chat_session_id: str
    
    @field_validator("chat_session_id")
    def ensure_session_id(cls, v):
        """Ensure chat_session_id is always a string"""
        if v is None:
            raise ValueError("chat_session_id cannot be empty or null")
        return str(v)  # Convert to string if it's not already

@router.post("/deploy", response_model=ApiResponse)
async def deploy(request: DeployRequest) -> ApiResponse:
    """
    @Description:
        Deploy user app to production app on the coghub dokku server.
    @Params:
        project_id: str
        chat_session_id: str

    @Returns:
    """
    # Validate required fields
    if not request.project_id or request.project_id.strip() == "":
        raise HTTPException(status_code=400, detail="project_id is required and cannot be empty")
    
    # Validate required fields
    if not request.chat_session_id or request.chat_session_id.strip() == "":
        raise HTTPException(status_code=400, detail="chat_session_id is required and cannot be empty")
        
    logger = AppLogger("app/api/user_project/deploy", request.project_id)
    
    project_id = request.project_id
    chat_session_id = request.chat_session_id
    deploy_id = str(uuid.uuid4())
    deployment_start = datetime.now(timezone.utc)

    try:
        prod_app_name = f"cognix-{project_id}"

        #Retrieve necessary data and setup, to clone repo
        project_data = DatabaseOperations.get_project(project_id)
        #Retrieve production deployment data
        project_deployment = DatabaseOperations.get_production_deployment(project_id)

        repo_manager = RepoManager(project_id=project_id, user_id=project_data.user_id, repo_id=int(project_data.repo_id), chat_session_id=chat_session_id
        , thread_id=str(uuid.uuid4()), is_production=True)

        #Clone the repo first
        await repo_manager.async_setup()
        #Return build error if exists
        success, result = await repo_manager.deploy_to_production(project_id, prod_app_name, deploy_id)

        if not success:
            # Record failure
            DatabaseOperations.update_production_deployment(project_id, {
                "last_deploy_status": "failed",
                "last_deploy_error": result,
            })
            repo_manager.cleanup()
            logger.error(func_name="deploy", msg=f"Deployment failed, {result}")
            return JSONResponse(
                status_code=500,
                content=ApiResponse(success=False, error=result, data=None).model_dump()
            )

        # ===== Phase 2 : Update production deployment data or trigger letsencrypt if not yet =====
        #Error no production app configured before if row is missing
        if not project_deployment or project_deployment.prod_dokku_status == "none":
            repo_manager.cleanup()
            logger.error(func_name="deploy", msg="Deployment failed, no production app configured on coghub")
            return JSONResponse(
                status_code=500,
                content=ApiResponse(success=False, data=None, error="Deployment failed, no production app configured on coghub").model_dump()
            )
        
         # ── First deploy: set up ports + SSL, mark as ready ──────────────────
        if project_deployment.prod_dokku_status == "created":
            ssl_success, ssl_msg = repo_manager.dokku_client.https_encrypt_app(prod_app_name)
            if not ssl_success:
                logger.error(func_name="deploy", msg=f"SSL setup failed (non-fatal): {ssl_msg}")
                # Continue anyway — app is deployed, just on HTTP for now
            DatabaseOperations.update_production_deployment(project_id, {
                "prod_dokku_status": "ready",
                "last_deploy_status": "success",
                "last_deploy_at": datetime.now(timezone.utc).isoformat(),
                "last_deploy_error": None,
            })
        else:
            # Subsequent deploys — just update status
            DatabaseOperations.update_production_deployment(project_id, {
                "last_deploy_status": "success",
                "last_deploy_at": datetime.now(timezone.utc).isoformat(),
                "last_deploy_error": None,
            })

        #Insert into deployment history for only successful ones at the moment
        deployment_end = datetime.now(timezone.utc)
        deployment_history_result = DatabaseOperations.insert_user_production_deployment_history(
            UserProductionDeploymentHistory(
                id=str(uuid.uuid4()),
                project_id=project_id,
                image_tag=deploy_id,
                deploy_status="success",
                deploy_started_at=deployment_start,
                deploy_finished_at=deployment_end
            )
        )

        #Clean up
        repo_manager.cleanup()

        return JSONResponse(
            status_code=200,
            content=ApiResponse(success=True, data={"url": project_deployment.prod_url or "", "last_deployed_at": datetime.now(timezone.utc).isoformat()}, error=None).model_dump()
        )

    except Exception as e:
        repo_manager.cleanup()
        logger.error(func_name="deploy", msg=f"Error: {e}")
        return JSONResponse(
            status_code=500,
            content=ApiResponse(success=False, error=str(e), data=None).model_dump()
        )