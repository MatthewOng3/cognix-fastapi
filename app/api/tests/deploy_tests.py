"""
TESTING APP PREVIEW UPDATING
"""
from fastapi import APIRouter, HTTPException, Path, Query
from app.models.chat import ChatUserMessageRequest, ChatResponse, ZepMessage
from app.services.github.functions import git_read_file, git_repo_get_files_in_directory, git_update_file
from app.services.github.github_client import git
from app.util.function.deployment import trigger_deployment
from app.util.types.api import ApiResponse

router = APIRouter();
 
@router.post("/update-preview", response_model=ApiResponse)
async def deploy_trigger():
    """
    Retrieve all files from a GitHub repository by repo ID.
    
    """
    
    try:
        await trigger_deployment(repo_id="1031143317", project_id="9d0cef56-3d34-4fda-aba6-771969332157")
        
        return ApiResponse(success=True, data=None, error=None)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
 