"""
app/api/webcontainer/snapshot.py

Centralized snapshot generation endpoint.
Called by Next.js when snapshots are needed.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional
import os

from app.services.github.repo_manager import RepoManager
from app.services.webcontainer.snapshot_manager import SnapshotManager
from app.database.operations import DatabaseOperations

router = APIRouter(prefix="/api/webcontainer/snapshot")


class GenerateSnapshotRequest(BaseModel):
    project_id: str
    user_id: str
    repo_id: int
    force_regenerate: bool = False


class SnapshotResponse(BaseModel):
    success: bool
    project_id: str
    storage_path: Optional[str] = None
    size_bytes: Optional[int] = None
    deps_hash: Optional[str] = None
    error: Optional[str] = None


@router.post("/generate", response_model=SnapshotResponse)
async def generate_snapshot(request: GenerateSnapshotRequest):
    """
    Generate WebContainer snapshot for a project.
    
    This is the centralized snapshot generation endpoint.
    Called by:
    1. Project creation (initial snapshot)
    2. Snapshot retrieval route (if snapshot missing)
    3. Manual regeneration
    
    Returns snapshot metadata (not the binary data).
    """
    try:
        print(f"📦 [Snapshot API] Generating snapshot for project: {request.project_id}")
        
        # Check if snapshot already exists, might not need to but its a fast operation anyways
        snapshot_manager = SnapshotManager(request.project_id)
        existing_snapshot = DatabaseOperations.get_latest_snapshot(request.project_id)
        
        if existing_snapshot and not request.force_regenerate:
            print(f"✅ [Snapshot API] Snapshot already exists, returning metadata")
            return SnapshotResponse(
                success=True,
                project_id=request.project_id,
                storage_path=existing_snapshot['storage_path'],
                size_bytes=existing_snapshot['size_bytes'],
                deps_hash=existing_snapshot['deps_hash'],
            )
        
        # Clone repository temporarily
        repo_manager = RepoManager(
            project_id=request.project_id,
            user_id=request.user_id,
            repo_id=request.repo_id,
            chat_session_id="snapshot_generation",
            thread_id="snapshot_generation",
        )
        
        try:
            # Generate snapshot from current repo state
            storage_path = await repo_manager.create_webcontainer_snapshot()
            
            if not storage_path:
                raise Exception("Failed to create snapshot")
            
            # Get snapshot metadata
            snapshot_metadata = DatabaseOperations.get_latest_snapshot(request.project_id)
            
            print(f"✅ [Snapshot API] Snapshot generated successfully")
            
            return SnapshotResponse(
                success=True,
                project_id=request.project_id,
                storage_path=snapshot_metadata['storage_path'],
                size_bytes=snapshot_metadata['size_bytes'],
                deps_hash=snapshot_metadata['deps_hash'],
            )
            
        finally:
            # Cleanup repository
            repo_manager.cleanup()
        
    except Exception as e:
        print(f"❌ [Snapshot API] Error generating snapshot: {e}")
        return SnapshotResponse(
            success=False,
            project_id=request.project_id,
            error=str(e),
        )


@router.get("/exists/{project_id}")
async def check_snapshot_exists(project_id: str):
    """
    Quick check if snapshot exists for a project.
    Used by Next.js to decide whether to generate.
    """
    try:
        snapshot = DatabaseOperations.get_latest_snapshot(project_id)
        
        return {
            "exists": snapshot is not None,
            "project_id": project_id,
            "metadata": {
                "deps_hash": snapshot.get('deps_hash') if snapshot else None,
                "created_at": snapshot.get('created_at') if snapshot else None,
                "size_bytes": snapshot.get('size_bytes') if snapshot else None,
            } if snapshot else None
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))