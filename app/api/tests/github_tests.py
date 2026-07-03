"""
TESTING GITHUB FUNCTIONALITY
"""
from fastapi import APIRouter, HTTPException, Query
from app.models.chat import ChatUserMessageRequest, ChatResponse, ZepMessage
from app.services.github.functions import git_read_file, git_repo_get_files_in_directory, git_update_file
from app.services.github.github_client import git
from app.util.types.api import ApiResponse

router = APIRouter()
 
@router.get("/get-files", response_model=ApiResponse)
async def github_get_files(repo_id: int = Query(..., description="GitHub repository ID")) -> ApiResponse:
    """
    Retrieve all files from a GitHub repository by repo ID.
    """
    try:
        files = git_repo_get_files_in_directory(repo_id)  # Replace with your actual function
        random = files[2]
        print("FILES GRABBED", files)
        file_content = git_read_file(repo_id, random)

        use_effect_code = """
        useEffect(() => {
        if (userId && !loading) {
            fetchProjects();
        }
        }, [userId, loading]);
        """
        
        git_update_file(repo_id, random, "Test commit", use_effect_code)
        
        
        git.close();

        return ApiResponse(success=True, data=files)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
 