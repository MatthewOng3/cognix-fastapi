# app/api/routes/projects.py (or wherever your FastAPI routes are)

from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel
from app.services.github.repo_manager import RepoManager
from app.util.logger import AppLogger

router = APIRouter(prefix="/api/projects", tags=["projects"])

class BuildDevImageRequest(BaseModel):
    user_id: str
    repo_id: int # GitHub repo ID or "username/repo"
    branch: str = "main"

class BuildDevImageResponse(BaseModel):
    success: bool
    message: str
    image_tag: str | None = None
    error: str | None = None

@router.post("/{project_id}/build-dev-image")
async def build_dev_image(
    project_id: str,
    request: BuildDevImageRequest,
    background_tasks: BackgroundTasks
):
    """
    Pre-build the development Docker image for a project.
    
    This runs in the background and caches the :latest dev image
    so it's ready when the AI agent needs it.
    """
    print("TRIGGERING DEV IMAGE BUILD", project_id, request)
    # Run the build in the background (don't block response)
    background_tasks.add_task(
        _build_dev_image_task,
        project_id=project_id,
        user_id=request.user_id,
        repo_id=request.repo_id,
        branch=request.branch
    )
    
    return BuildDevImageResponse(
        success=True,
        message="Dev image build started in background",
        image_tag=None
    )

async def _build_dev_image_task(
    project_id: str,
    user_id: str,
    repo_id: int,
    branch: str
):
    """
    Background task to build the dev image.
    """
    logger = AppLogger(
        module_name="build_dev_image_task",
        project_id=project_id,
        chat_session_id="system",
        thread_id="system"
    )
    
    repo_manager = None
    
    try:
        logger.info(
            func_name="_build_dev_image_task",
            msg=f"🛠️ Starting dev image pre-build for project {project_id} and {repo_id}"
        )
        
        # Create RepoManager instance
        repo_manager = RepoManager(
            project_id=project_id,
            chat_session_id="system",
            thread_id="system",
            user_id=user_id,
            repo_id=repo_id,
            branch=branch
        )
        
        # Async setup (cloning) to prevent blocking
        await repo_manager.async_setup()

        # Build the dev image (this will cache it as :latest)
        dev_image = await repo_manager.get_dev_image_async()
        
        logger.info(
            func_name="_build_dev_image_task",
            msg=f"✅ Dev image pre-built successfully: {dev_image}"
        )
        
    except FileNotFoundError as e:
        logger.error(
            func_name="_build_dev_image_task",
            msg=f"❌ Dockerfile.dev not found: {e}"
        )
        # Could send notification to user or create a DB record
        
    except Exception as e:
        logger.error(
            func_name="_build_dev_image_task",
            msg=f"❌ Failed to pre-build dev image: {e}"
        )
        
    finally:
        # Clean up the cloned repo
        if repo_manager:
            repo_manager.cleanup()