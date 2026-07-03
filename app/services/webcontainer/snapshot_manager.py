import hashlib
import json

import httpx
from typing import Dict, Any, Optional
from app.config import settings
from app.supabase.server import supabase

class SnapshotManager:
    """
    WebContainer snapshot generation and management for instant browser previews.
    Manages WebContainer snapshots for projects
    """
    
    def __init__(self, project_id: str):
        self.project_id = project_id
        self.supabase = supabase
    
    def calculate_dependency_hash(self, package_json: Dict[str, Any]) -> str:
        """
        Calculate MD5 hash of package.json dependencies
        
        Args:
            package_json: Parsed package.json content
            
        Returns:
            Hash string for dependency tracking
        """
        # Extract dependencies and devDependencies
        deps = {
            **package_json.get("dependencies", {}),
            **package_json.get("devDependencies", {})
        }
        
        # Normalize to ensure consistent hashing
        normalized = json.dumps(deps, sort_keys=True)
        
        # Calculate hash
        hash_obj = hashlib.md5(normalized.encode('utf-8'))
        return hash_obj.hexdigest()
    
    def generate_snapshot(self, file_tree: Dict[str, Any]) -> str:
        """
        Generate WebContainer FileSystemTree as JSON
        
        Returns JSON string (not msgpack binary)
        """
        webcontainer_tree = {}
        
        excluded = {
            'node_modules', '.git', '.next', 'dist', 'build',
            '.github', 'Dockerfile', '.env'
        }
        
        for filepath, content in file_tree.items():
            if any(filepath.startswith(ex) or ex in filepath.split('/') 
                   for ex in excluded):
                continue
            
            parts = filepath.split('/')
            current = webcontainer_tree
            
            # Build directory structure
            for part in parts[:-1]:
                if part not in current:
                    current[part] = {'directory': {}}
                current = current[part]['directory']
            
            # Add file with STRING contents
            filename = parts[-1]
            
            if isinstance(content, dict):
                # Convert to JSON string (package.json, etc.)
                file_content = json.dumps(content, indent=2)
            else:
                file_content = str(content)
            
            current[filename] = {
                'file': {
                    'contents': file_content  # ← Must be string!
                }
            }
        
        # ✅ Return as JSON string
        return json.dumps(webcontainer_tree)
    
    async def save_snapshot(
        self, 
        snapshot_json: str, 
        deps_hash: str
    ) -> str:
        """
        Save snapshot to Supabase Storage encoded as bytes and record metadata in
        project webcontainer snapshots table
        
        Args:
            snapshot_data: Msgpack-encoded binary data
            deps_hash: Hash of package.json dependencies
            
        Returns:
            Storage path where snapshot was saved
        """
        # Upload to Supabase Storage
        file_path = f"{self.project_id}/latest.json"  # ← .json extension
        
        self.supabase.storage.from_('app-snapshots').upload(
            file_path,
            snapshot_json.encode('utf-8'),  # Encode string to bytes
            {
                'content-type': 'application/json',  # ← JSON content type
                'upsert': 'true'
            }
        )
        
        # Save metadata to database
        self.supabase.table('project_webcontainer_snapshots').upsert({
            'project_id': self.project_id,
            'storage_path': file_path,
            'size_bytes': len(snapshot_json.encode('utf-8')),
            'deps_hash': deps_hash,
        }).execute()
        
        print(f"✅ Snapshot saved: {file_path}")
        print(f"   Size: {len(snapshot_json) / 1024:.2f} KB")
        print(f"   Deps hash: {deps_hash}")
        
        return file_path
    
    async def notify_frontend(self, deps_hash: str):
        """
        Notify Next.js frontend that snapshot is ready via webhook
        
        Args:
            deps_hash: Dependency hash for smart caching
        """
        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(
                    f"{settings.COGNIX_BASE_URL}/api/webcontainer/webhook",
                    json={
                        'projectId': self.project_id,
                        'depsHash': deps_hash,
                    },
                    timeout=10.0
                )
                
                if response.status_code == 200:
                    print(f"✅ Frontend notified for project: {self.project_id}")
                else:
                    print(f"❌ Failed to notify frontend: {response.text}")
            except Exception as e:
                print(f"❌ Error notifying frontend: {e}")
    
    async def create_and_save_snapshot(
        self, 
        file_tree: Dict[str, Any]
    ) -> Optional[str]:
        """
        Complete snapshot pipeline: generate, save, and notify
        
        Args:
            file_tree: Dictionary of project files
            
        Returns:
            Storage path of saved snapshot, or None if failed
        """
        try:
            print(f"📦 Creating snapshot for project: {self.project_id}")
            
            # 1. Extract package.json for dependency tracking
            package_json = file_tree.get('package.json', {})
            if isinstance(package_json, str):
                package_json = json.loads(package_json)
            
            deps_hash = self.calculate_dependency_hash(package_json)
            print(f"🔑 Dependency hash: {deps_hash}")
            
            # 2. Generate snapshot (excluding node_modules)
            snapshot_data = self.generate_snapshot(file_tree)
            print(f"📦 Snapshot size: {len(snapshot_data) / 1024:.2f} KB")
            
            # 3. Save to Supabase
            storage_path = await self.save_snapshot(snapshot_data, deps_hash)
            
            # 4. Notify frontend via webhook → SSE
            await self.notify_frontend(deps_hash)
            
            print("✅ Snapshot pipeline complete!")
            return storage_path
            
        except Exception as e:
            print(f"❌ Snapshot pipeline failed: {e}")
            return None