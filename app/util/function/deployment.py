import os
import httpx
from fastapi import HTTPException

from app.config import settings
from app.database.operations import DatabaseOperations

# ENV can be "DEV" or "PROD"
ENV = os.getenv("ENV", "DEV").upper()

# Read URLs from environment variables with sensible defaults
NEXTJS_URLS = {
    "DEV": f"{settings.COGNIX_API_URL}/project_preview/ai_trigger",
    "PROD": f"{settings.COGNIX_API_URL}/project_preview/ai_trigger",
}

async def trigger_deployment(repo_id: int, project_id: str):
    """
    Sends a POST request to the Next.js API route to trigger a preview update in the frontend. 

    :param repo_id: Repository numeric ID
    :param project_id: Project identifier string
    :return: JSON response from Next.js API
    """
    url = NEXTJS_URLS.get(ENV)
    
    if not url:
        raise ValueError(f"No Next.js backend URL configured for environment '{ENV}'")

    project = await DatabaseOperations.get_project(
        project_id=project_id
    )
    
    payload = {
        "repoId": repo_id,
        "projectId": project_id,
        "repoUrl": project["repo_url"]
    }
     
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload)
            print("Trigger deployment response", response.json())
            response.raise_for_status()  # raises HTTPError for non-2xx responses
            return response.json()

    except httpx.RequestError as e:
        raise HTTPException(status_code=500, detail=f"Error connecting to Next.js server: {str(e)}")
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=f"Next.js API returned error: {e.response.text}")
