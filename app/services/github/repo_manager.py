from concurrent.futures import ThreadPoolExecutor
import subprocess
from sqlalchemy import false
from starlette.concurrency import run_in_threadpool
from jinja2 import Environment, FileSystemLoader
import fnmatch
import json
import os
import re
import tempfile
from pathlib import Path
import threading
from typing import Any, List, Optional, Tuple
from app.config import settings
from app.services.pinecone.types import FileMetadata, FileMetadataToolArgs
from app.services.supabase.supabase_migrations import is_supabase_configured
from docker.models.images import Image
import requests
from git import Actor, GitCommandError, Repo
import tarfile
import io
from typing import BinaryIO
from app.services.dokku.cognix_hub_dokku import CognixHubDokku

import docker
import docker.errors
 
from app.agent.developer.tools.vector_utils import create_file_vector_metadata, extract_js_ts_metadata
from app.database.operations import DatabaseOperations
from app.services.docker_service import (
    DEFAULT_BASE_IMAGE_NAME,
    FALLBACK_IMAGE_NAME,
    does_image_exist,
    does_image_exist_dockerhub,
)
from app.services.github.github_client import git, token
from app.services.pinecone.vector import (
    vec_delete_file_metadata,
    vec_upsert_file_metadata,
)
from docker.errors import DockerException

from app.services.supabase.supabase_management import SupabaseManagement
from app.services.webcontainer.snapshot_manager import SnapshotManager
from app.util.llm_event_streamer import LlmEventStreamer, StreamEvent
from app.util.logger import AppLogger

try:
    from docker.client import from_env
    client = from_env()
    client.ping()  # test connection
except DockerException:
    client = None
    print("⚠️ Docker daemon not available. Running in limited mode.")

SUPABASE_MIGRATIONS_DIR = "supabase/migrations"



def normalise_file_path(path: Path | str) -> Path | str:
    return os.path.normpath(path)


def normalize_llm_param(param):
    """Normalize LLM parameters: convert empty strings to None for proper handling."""
    if param == "" or param is None:
        return None
    return param

# Global shared pool, creates a SHARED thread pool when your app starts
_indexing_pool = ThreadPoolExecutor(
    max_workers=8,
    thread_name_prefix="batch-indexer" # Names threads "batch-indexer-1", "batch-indexer-2", etc.
)


class RepoManager:
    def __init__(self, project_id: str, chat_session_id: str, thread_id: str, user_id: str, repo_id: str | int, streamer: Optional[LlmEventStreamer] = None, branch: str = "main", is_production: bool = False):
        """:param repo_id: Repository identifier, e.g. "username/repo"
        :param branch: Branch to commit changes to (default: main)
        """
        self.project_id = project_id
        self.user_id = user_id
        self.dokku_app_name = f"cognix-{self.project_id}" if is_production else f"preview-cognix-{self.project_id}" 
        self.dokku_client = CognixHubDokku(self.dokku_app_name, self.project_id)
        self.repo = git.get_repo(repo_id)
        self.repo_name = self.repo.name
        self.local_path = None
        self.local_repo = None
        self.branch = branch
        self.streamer = streamer
        self._staged_changes = {}  # {filepath: {"action": "create/edit/delete", "content": str or None}}
        self.lint_config_exists = False
        self.excluded_secrets = {"DOCKERHUB_TOKEN", "DOCKERHUB_USERNAME", "SSH_DOKKU_PRIVATE_KEY"}
        self.logger = AppLogger("app/services/github -- RepoManager", self.project_id, chat_session_id, thread_id)
        self._pending_index: List[Tuple[str, FileMetadataToolArgs]] = []
        # Lock to prevent race conditions when multiple threads access the list above 
        self._index_lock = threading.Lock()
        self._indexing_future = None
        # self.setup() # Removing setup from init to prevent blocking

    def _is_ignored(self, rel_path: str) -> bool:
        """Return True if the given repository-relative path should be ignored.

        Currently ignores any path that starts with .github (files or directories).
        """
        try:
            p = str(rel_path).replace("\\", "/").lstrip("./")
        except Exception:
            p = str(rel_path)

        ignored = (
            p == "github/workflows"
            or p.startswith("github/")
            or p.startswith("Dockerfile")
        )

        #print(f"[RepoManager._is_ignored] rel_path={rel_path} -> normalized={p}, ignored={ignored}")
        return p == "github/workflows" or p.startswith("github/") or p.startswith("Dockerfile")

    def setup(self):
        self.clone_repo()

        root_files = self.get_files_in_directory()
        for file_path in root_files:
            if "eslint" in file_path:
                self.lint_config_exists = True
                break

    async def async_setup(self):
        """Async version of setup to prevent blocking"""
        await self.clone_repo_async()
        
        # This part interacts with file system so should be safe or fast enough, 
        # but could also be wrapped if needed. listdir is fast for small repos.
        # Keeping it sync for now as it's just checking file existence on local fs.
        try:
             root_files = await run_in_threadpool(self.get_files_in_directory)
             for file_path in root_files:
                if "eslint" in file_path:
                    self.lint_config_exists = True
                    break
        except Exception as e:
            self.logger.error(func_name="async_setup", msg=f"Error in setup: {e}")

    async def clone_repo_async(self):
        """Async wrapper for clone_repo"""
        return await run_in_threadpool(self.clone_repo)

    def clone_repo(self):
        """Clone repo into a temporary directory with retry logic"""
        import time
        
        is_prod = settings.ENV == "production"
        base_dir = "/opt/cogbrain-user-repos" if is_prod else tempfile.gettempdir()
        tmp_dir = os.path.join(base_dir, f"cognix-temp-{next(tempfile._get_candidate_names())}")

        os.makedirs(tmp_dir, exist_ok=True)
        clone_url = self.repo.clone_url.replace("https://", f"https://{token}@")
        
        max_retries = 3
        retry_delay = 5  # seconds
        
        for attempt in range(max_retries):
            try:
                self.logger.info(
                    func_name="clone_repo",
                    msg=f"Clone attempt {attempt + 1}/{max_retries} for branch '{self.branch}'"
                )
                
                self.local_repo = Repo.clone_from(clone_url, tmp_dir, branch=self.branch)
                
                self.local_path = tmp_dir
                print("=========================")
                print(f"Local path to repo: {self.local_path}")
                print(f"Cloned branch: {self.branch}")
                print("=========================")
                
                return tmp_dir
                
            except Exception as e:
                error_msg = str(e)
                
                self.logger.error(
                    func_name="clone_repo",
                    msg=f"Clone attempt {attempt + 1} failed: {error_msg}"
                )
                
                # Clean up failed attempt
                if os.path.exists(tmp_dir):
                    import shutil
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    os.makedirs(tmp_dir, exist_ok=True)
                
                # If this isn't the last attempt, wait and retry
                if attempt < max_retries - 1:
                    self.logger.info(
                        func_name="clone_repo",
                        msg=f"Waiting {retry_delay} seconds before retry..."
                    )
                    time.sleep(retry_delay)
                else:
                    # Last attempt failed, try without branch specification
                    try:
                        self.logger.info(
                            func_name="clone_repo",
                            msg="Final attempt: cloning default branch"
                        )
                        
                        self.local_repo = Repo.clone_from(clone_url, tmp_dir)
                        self.branch = self.local_repo.active_branch.name
                        self.local_path = tmp_dir
                        
                        print("=========================")
                        print(f"Local path to repo: {self.local_path}")
                        print(f"Cloned default branch: {self.branch}")
                        print("=========================")
                        
                        return tmp_dir
                        
                    except Exception as final_error:
                        self.logger.error(
                            func_name="clone_repo",
                            msg=f"All clone attempts failed: {final_error}"
                        )
                        raise

    def log_repo_structure(self):
        """Log the full directory tree for debugging purposes"""
        if not self.local_path or not os.path.exists(self.local_path):
            print("[RepoManager] Repo path does not exist!")
            return

        print(f"[RepoManager] Directory structure of {self.local_path}:")
        for root, dirs, files in os.walk(self.local_path):
            level = root.replace(self.local_path, "").count(os.sep)
            indent = " " * 4 * level
            print(f"{indent}{os.path.basename(root)}/")
            subindent = " " * 4 * (level + 1)
            for f in files:
                print(f"{subindent}{f}")

    # TODO Re-enable this, but allow for multiple files at once.
    def lint_file(self, file_path) -> tuple[bool, str, Optional[docker.models.containers.Container]]:
        # DIsabling this for now.
        if 1 == 1:
            return True, "", None
        file_path = normalise_file_path(file_path)
        if not self.lint_config_exists:
            return True, "", None
        return self.run_docker_command(f"npx next lint --fix --file {file_path}", False)

    def get_repo_secret_names(self) -> list[str]:
        """Fetch all secret names for a given repository.

        :return: List of secret names (without values)
        """
        try:
            secrets = self.repo.get_secrets(secret_type="actions")  # PaginatedList[Secret]
            secret_names = [s.name for s in secrets if s.name not in self.excluded_secrets]  # Iterate directly
            print("Secrets retrieved from repository", secret_names)
            return secret_names
        except Exception as e:
            print(f"Error fetching secrets in get_repo_secret_names: {e}")
            return []
 

    def get_files_in_directory(self, dir_path: str = "", include_dirs:bool = False) -> list[str]:
        """List files in a given directory (non-recursive).
        dir_path is relative to repo root.
        """
        dir_path = normalise_file_path(dir_path)
        abs_dir = os.path.join(self.local_path, dir_path)
        if not os.path.isdir(abs_dir):
            raise NotADirectoryError(f"{dir_path} is not a valid directory")
        results = []
        for f in os.listdir(abs_dir):
            rel = normalise_file_path(os.path.join(dir_path, f))
            if self._is_ignored(rel):
                continue
            if os.path.isfile(os.path.join(abs_dir, f)) or include_dirs:
                results.append(rel)
        return results

    def directory_exists(self, dir_path: str = "") -> bool:
        """Check if a directory exists in the repository.
        dir_path is relative to repo root.
        """
        dir_path = normalise_file_path(dir_path)
        abs_dir = os.path.join(self.local_path, dir_path)
        return os.path.isdir(abs_dir)

    def file_exists(self, file_path: str) -> bool:
        """Check if a file exists in the repository.
        file_path is relative to repo root.
        """
        file_path = normalise_file_path(file_path)
        if self._is_ignored(file_path):
            return False
        abs_path = os.path.join(self.local_path, file_path)
        return os.path.isfile(abs_path)

    def create_directory(self, dir_path: str):
        """Create a directory in the repository.
        dir_path is relative to repo root.
        """
        dir_path = normalise_file_path(dir_path)
        abs_path = os.path.join(self.local_path, dir_path)
        os.makedirs(abs_path, exist_ok=True)

    def get_all_files(self, dir_path: str = ""):
        """Recursively list all files starting from dir_path ("" means repo root).
        """
        dir_path = normalise_file_path(dir_path)
        abs_dir = os.path.join(self.local_path, dir_path)
        if not os.path.isdir(abs_dir):
            raise NotADirectoryError(f"{dir_path} is not a valid directory")
        file_list = []
        for root, _, files in os.walk(abs_dir):
            rel_root = os.path.relpath(root, self.local_path)
            rel_root = "" if rel_root == "." else rel_root
            if self._is_ignored(rel_root):
                continue
            for f in files:
                file_list.append(normalise_file_path(os.path.join(rel_root, f)))
        return file_list

    def clone_repo_to_temp_dir(self):
        """Downloads a GitHub repo as a tarball/zip and extracts it into a temp dir.
        Returns the local path.
        """
        archive_url = self.repo.get_archive_link("tarball", ref=self.branch)

        tmpdir = tempfile.mkdtemp(prefix="agent-repo-")
        archive_path = Path(tmpdir) / "repo.tar.gz"

        # Download tarball
        r = requests.get(archive_url, headers={"Authorization": f"token {token}"})
        r.raise_for_status()
        with open(archive_path, "wb") as f:
            f.write(r.content)

        # Extract
        import tarfile
        with tarfile.open(archive_path, "r:gz") as tar:
            tar.extractall(path=tmpdir)

        # Find the extracted folder (GitHub tarballs nest under repo-commitsha/)
        dirs = [d for d in Path(tmpdir).iterdir() if d.is_dir()]
        if not dirs:
            raise RuntimeError("Failed to extract repo archive")
        return str(dirs[0])

    def create_file(self, file_path: str, content: str, file_metadata: FileMetadataToolArgs):
        """Stage a new file for creation"""
        file_path = normalise_file_path(file_path)
        abs_path = os.path.join(self.local_path, file_path)
        if os.path.exists(abs_path):
            raise FileExistsError(f"{file_path} already exists")
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(content)
        self._staged_changes[file_path] = {"action": "create", "content": content}

        # ✅ Accumulate in memory for batch index update at the end
        with self._index_lock:
            self._pending_index.append(file_metadata)

    def read_file(self, file_path: str) -> str:
        """Read a file (reflect staged changes first)"""
        file_path = normalise_file_path(file_path)
        
        if self._is_ignored(file_path):
            raise PermissionError(f"Access to ignored path '{file_path}' is disabled")
        abs_path = os.path.join(self.local_path, file_path)
        if not os.path.exists(abs_path):
            raise FileNotFoundError(f"{file_path} does not exist")
        with open(abs_path, encoding="utf-8") as f:
            return f.read()


    def edit_file(self, file_path: str, new_content: str, file_metadata: FileMetadataToolArgs):
        """Stage an edit (or creation if not existing yet)"""
        file_path = normalise_file_path(file_path)
        #print(f"[RepoManager.edit_file] Normalized path: {file_path}")

        if self._is_ignored(file_path):
            print(f"[RepoManager.edit_file] BLOCKED by ignore rules: {file_path}")
            raise PermissionError(f"Access to ignored path '{file_path}' is disabled")
        abs_path = os.path.join(self.local_path, file_path)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        #print(f"[RepoManager.edit_file] Writing to abs_path={abs_path}")
        
        try:
            with open(abs_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            print(f"[RepoManager.edit_file] Successfully wrote {len(new_content)} chars to {abs_path}")
        except Exception as e:
            print(f"[RepoManager.edit_file] ERROR writing to {abs_path}: {e}")
            raise
        self._staged_changes[file_path] = {"action": "edit", "content": new_content}

        # ✅ Always update vector embedding
        with self._index_lock:
            self._pending_index.append(file_metadata)

    def delete_file(self, file_path: str):
        """Stage a file for deletion"""
        file_path = normalise_file_path(file_path)
        if self._is_ignored(file_path):
            raise PermissionError(f"Access to ignored path '{file_path}' is disabled")
        abs_path = os.path.join(self.local_path, file_path)
        if os.path.exists(abs_path):
            os.remove(abs_path)
        self._staged_changes[file_path] = {"action": "delete", "content": None}

    def flush_pending_vector_index(self):
        """
        Batch index all pending files (call at workflow end)
        Main Thread:
        ├─ flush_pending_vector_index() called
        ├─ Copy pending files: [file1, file2, file3]
        ├─ Clear pending list
        ├─ Submit task to thread pool ✓
        └─ Return immediately (doesn't wait!)

        Thread Pool Queue:
        └─ [Task: _batch_index([file1, file2, file3])] ← Waiting for available thread
        
        """
        # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
        # GRAB PENDING ITEMS (THREAD-SAFE)
        # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
        with self._index_lock:
            # Check if there's anything to index
            if not self._pending_index:
                return
            # Copy the list so we can work with it outside the lock
            batch = self._pending_index.copy()
            self._pending_index.clear()
        
        # Store the future so we can wait for it later
        self._indexing_future = _indexing_pool.submit(self._batch_index, batch)
        print(f"[Main Thread] Queued {len(batch)} files for background indexing")
    
    def _batch_index(self, batch: List[Tuple[str, FileMetadataToolArgs]]):
        """
        Background worker function that extracts metadata and indexes to Pinecone.
        
        This runs in a thread pool worker thread, NOT the main thread.
        It processes all files in the batch with a single Pinecone API call.
        
        Args:
            batch: List of dicts, each containing:
                   - file_path: str
                   - content: str
                   - tool_args: FileMetadataToolArgs
        """
        print(f"[Background Thread] Starting indexing for {len(batch)} files...")
        try:
            # We keep a per-file content map so the vector layer can build both:
            # 1. a coarse file record and
            # 2. fine-grained chunk records for precise retrieval.
            complete_metadata_list: List[FileMetadata] = []
            file_contents_by_path: dict[str, str] = {}
            for item in batch:
                file_path = item["file_path"]
                content = item["content"]
                file_contents_by_path[file_path] = content
                print(
                    f"[Background Thread] Preparing metadata for {file_path} "
                    f"content_chars={len(content)}"
                )
                
                # Extract static metadata using regex (~5-10ms per file)
                # This parses imports, exports, functions, classes, etc.
                static_metadata = extract_js_ts_metadata(file_path, content)

                # Combine agent-provided metadata with auto-extracted metadata
                complete_metadata = FileMetadata(
                    # From tool args (provided by agent):
                    file_path=file_path,
                    purpose=item["purpose"],
                    features=item["features"],
                    keywords=item["keywords"],
                    
                    # From static extraction (auto-extracted):
                    defined_symbols=static_metadata.get("defined_symbols", []),
                    dependencies=static_metadata.get("depends_on", []),
                )

                complete_metadata_list.append(complete_metadata)

            print(f"[Background Thread] Extracted metadata for {len(complete_metadata_list)} files")
            vec_upsert_file_metadata(
                project_id=self.project_id,
                user_id=self.user_id,
                metadata_list=complete_metadata_list,
                file_contents=file_contents_by_path,
            )
            
            print(f"✓ Batch indexed {len(batch)} files")
            
        except Exception as e:
            print(f"✗ Batch indexing failed: {e}")
            # Could retry or log to DB

    def cleanup(self):
        """Delete the temp directory after use with support for Windows read-only files"""
        # 1. WAIT FOR INDEXING TO FINISH
        if hasattr(self, '_indexing_future') and self._indexing_future:
            print("[Cleanup] Waiting for background indexing to complete...")
            try:
                # This blocks the main thread until the indexing is finished
                self._indexing_future.result(timeout=60) 
            except Exception as e:
                print(f"[Cleanup] Indexing task failed or timed out: {e}")

        if not self.local_path or not os.path.exists(self.local_path):
            return

        
        import shutil
        import stat
        import time

        def remove_readonly(func, path, excinfo):
            """Clear the readonly bit and retry the removal"""
            os.chmod(path, stat.S_IWRITE)
            func(path)

        # 1. Close the Repo object explicitly
        if self.local_repo:
            try:
                # GitPython's Repo object has a close() method in newer versions
                # It's vital to close it to release file locks on Windows
                self.local_repo.close()
            except Exception:
                pass
            self.local_repo = None
        
        # 2. Attempt deletion with retries
        max_retries = 3
        for attempt in range(max_retries):
            try:
                # onerror (or on_exc in newer Python) handles the permission issue
                shutil.rmtree(self.local_path, onerror=remove_readonly)
                self.logger.info(func_name="cleanup", msg=f"✓ Cleaned up: {self.local_path}")
                self.local_path = None
                return
            except Exception as e:
                if attempt < max_retries - 1:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                
                # Final fallback
                self.logger.error(func_name="cleanup", msg=f"✗ Failed cleanup: {e}")
                shutil.rmtree(self.local_path, ignore_errors=True)

    def update_vectors(self):
        # TODO Move this to a background, non-blocking task.
        # Update vector db.
        self._update_vectors()

    def has_changes(self) -> bool:
        """Check if there are any staged changes or uncommitted git changes"""
        # Check our internal tracking first
        if self._staged_changes:
            return True

        # Check git working directory status
        try:
            # Check if working tree is dirty (has uncommitted changes)
            return self.local_repo.is_dirty(untracked_files=True)
        except Exception as e:
            print(f"Warning: Could not check git status: {e}")
            # If we can't check git status, assume there are changes to be safe
            return True

    def get_project_packages(self) -> list[str]:
        """
        Reads package.json from the repo and returns a list of dependencies
        in the format 'package@version'.
        """
        package_json_path = Path(self.local_path) / "package.json"

        if not package_json_path.exists():
            raise FileNotFoundError("package.json not found in the repository")

        with open(package_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        deps = data.get("dependencies", {})
        dev_deps = data.get("devDependencies", {})
        
        # Convert both dicts to list of "name@version"
        formatted = [
            f"{name}@{version}" for name, version in {**deps, **dev_deps}.items()
        ]

        return formatted

    def get_change_summary(self) -> dict:
        """Get summary of all changes made"""
        summary = {
            "staged_changes": len(self._staged_changes),
            "files_changed": list(self._staged_changes.keys()),
            "change_types": {},
            "has_changes": self.has_changes(),
        }

        # Count change types
        for change in self._staged_changes.values():
            action = change["action"]
            summary["change_types"][action] = summary["change_types"].get(action, 0) + 1

        return summary

    def commit_and_push(self, message: str, force: bool = False):
        """Commit all changes and push as one commit"""
        repo = self.local_repo
        repo.git.add(A=True)
        cognix_actor = Actor("CognixWorker", "CognixWorker@users.noreply.github.com")
        repo.index.commit(message, author=cognix_actor, committer=cognix_actor)
        origin = repo.remote(name="origin")
        origin.push(self.branch, force=force)
        self.update_vectors();

    def commit_and_push_if_changes(self, message: str, force: bool = False) -> dict:
        """Only commit and push if there are actual changes"""
        if not self.has_changes():
            return {
                "committed": False,
                "message": "No changes to commit",
            }
        try:
            self.commit_and_push(message, force=force)
            return {
                "committed": True,
                "message": "Successfully committed and pushed",
            }
        except Exception as e:
            return {
                "committed": False,
                "message": f"Failed to commit and push: {e!s}",
                "error": str(e),
            }

    def get_project_structure(self, depth: int = 8, root_path: str = "src") -> str:
        """Get an overview of the project's directory structure and organization.

        Use this tool at the beginning to understand how the project is organized,
        find key directories, and understand the codebase layout before making changes.

        Args:
        ----
            depth: How deep to explore directories (default: 2 levels)

        Returns: Tree-like structure showing project organization

        Example Usage:
        - Initial exploration: get_project_structure()
        - Deeper dive: get_project_structure(depth=3)

        """
        try:
            structure = []
            SKIP = {"node_modules", ".next", ".git", "__pycache__", "dist", ".turbo"}

            def explore_directory(path: str, current_depth: int, display_depth: int):
                if current_depth > depth:
                    return

                try:
                    files = self.get_files_in_directory(path, True)
                    for file in files:
                        full_path = str(file)  # ✅ file is already the correct relative path
                        display_name = os.path.basename(str(file))
                        
                        if display_name in SKIP:
                            continue
                        
                        if self.directory_exists(full_path):
                            structure.append("  " * display_depth + f"📁 {display_name}/")
                            explore_directory(full_path, current_depth + 1, display_depth + 1)
                        else:
                            structure.append("  " * display_depth + f"📄 {display_name}")
                except:
                    pass

            if root_path and self.directory_exists(root_path):
                structure.append(f"📁 {root_path}/")
                explore_directory(root_path, 0, 1)
            else:
                explore_directory("", 0, 0)

            return "\n".join(structure)
        except Exception as e:
            return f"Error getting project structure: {e!s}"
    
    def _update_vectors(self):
        ids_to_delete = []
        vectors_to_upsert= []
        file_contents_by_path: dict[str, str] = {}
        for path, change in self._staged_changes.items():
            action = change["action"]
            if action in ("create", "edit"): #TODO Possible remove these and put in create and edit file functions
                vectors_to_upsert.append(create_file_vector_metadata(path, change["content"]))
                file_contents_by_path[path] = change["content"]
            elif action == "delete":
                ids_to_delete.append(f"{self.project_id}_{path}")

        if len(vectors_to_upsert) > 0:
            print(
                f"[RepoManager][_update_vectors] Upserting {len(vectors_to_upsert)} files "
                f"with chunk content for project {self.project_id}"
            )
            vec_upsert_file_metadata(
                self.project_id,
                self.user_id,
                vectors_to_upsert,
                file_contents=file_contents_by_path,
            )
        if len(ids_to_delete) > 0:
            vec_delete_file_metadata(self.user_id, ids_to_delete)

        self._staged_changes.clear()

    def search_files(
        self,
        pattern: str | None = None,
        name: str | None = None,
        extension: str | None = None,
        directory: str | None = None,
        recursive: bool = True,
        case_sensitive: bool = False,
        max_results: int = 100,
    ) -> dict[str, Any]:
        """Universal file search tool"""
        # Normalize LLM parameters
        pattern = normalize_llm_param(pattern)
        name = normalize_llm_param(name)
        extension = normalize_llm_param(extension)
        directory = normalize_llm_param(directory)

        directory = normalise_file_path(directory) if directory else ""
        search_dir = os.path.join(self.local_path, directory)

        if not os.path.isdir(search_dir):
            return {"files": [], "total_found": 0, "truncated": False, "error": f"Directory '{directory}' does not exist"}

        files = []

        if recursive:
            for root, _, filenames in os.walk(search_dir):
                rel_root = os.path.relpath(root, self.local_path)
                rel_root = "" if rel_root == "." else rel_root
                if self._is_ignored(rel_root):
                    continue
                for filename in filenames:
                    file_path = normalise_file_path(os.path.join(rel_root, filename))
                    if self._is_ignored(file_path):
                        continue
                    files.append(file_path)
        else:
            for filename in os.listdir(search_dir):
                file_path = os.path.join(search_dir, filename)
                if os.path.isfile(file_path):
                    rel_path = normalise_file_path(os.path.join(directory, filename))
                    if self._is_ignored(rel_path):
                        continue
                    files.append(rel_path)

        # Apply filters
        filtered_files = []
        for file_path in files:
            filename = os.path.basename(file_path)

            # Skip .git/.github and common ignore patterns
            if ".git" in file_path or self._is_ignored(file_path) or "__pycache__" in file_path or ".pyc" in file_path:
                continue

            # Pattern matching
            if pattern:
                if case_sensitive:
                    if not fnmatch.fnmatch(file_path, pattern):
                        continue
                elif not fnmatch.fnmatch(file_path.lower(), pattern.lower()):
                    continue

            # Name matching
            if name:
                if case_sensitive:
                    if name not in filename:
                        continue
                elif name.lower() not in filename.lower():
                    continue

            # Extension matching
            if extension:
                file_ext = os.path.splitext(filename)[1].lstrip(".")
                if case_sensitive:
                    if file_ext != extension:
                        continue
                elif file_ext.lower() != extension.lower():
                    continue

            # Get file stats
            abs_path = os.path.join(self.local_path, file_path)
            try:
                stat = os.stat(abs_path)
                filtered_files.append({
                    "path": file_path,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "type": "file",
                })
            except OSError:
                continue

        # Sort by modification time (newest first)
        filtered_files.sort(key=lambda x: x["modified"], reverse=True)

        total_found = len(filtered_files)
        truncated = total_found > max_results
        if truncated:
            filtered_files = filtered_files[:max_results]

        return {
            "files": filtered_files,
            "total_found": total_found,
            "truncated": truncated,
            "search_params": {
                "pattern": pattern,
                "name": name,
                "extension": extension,
                "directory": directory,
                "recursive": recursive,
                "case_sensitive": case_sensitive,
            },
        }

    def search_content(
        self,
        query: str,
        file_pattern: str | None = None,
        directory: str | None = None,
        regex: bool = False,
        case_sensitive: bool = False,
        context_lines: int = 2,
        max_results: int = 50,
        files_only: bool = False,
    ) -> dict[str, Any]:
        """Universal content search tool"""
        # Normalize LLM parameters
        file_pattern = normalize_llm_param(file_pattern)
        directory = normalize_llm_param(directory)

        directory = normalise_file_path(directory) if directory else ""
        search_dir = os.path.join(self.local_path, directory)

        if not os.path.isdir(search_dir):
            return {"matches": [], "files_searched": 0, "total_matches": 0, "error": f"Directory '{directory}' does not exist"}

        # Get files to search
        files_to_search = []
        for root, _, filenames in os.walk(search_dir):
            rel_root = os.path.relpath(root, self.local_path)
            rel_root = "" if rel_root == "." else rel_root
            if self._is_ignored(rel_root):
                continue
            for filename in filenames:
                rel_root = os.path.relpath(root, self.local_path)
                rel_root = "" if rel_root == "." else rel_root
                file_path = normalise_file_path(os.path.join(rel_root, filename))

                # Skip binary and irrelevant files
                if any(ext in filename.lower() for ext in [".pyc", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".woff", ".ttf", ".eot"]):
                    continue
                if ".git" in file_path or self._is_ignored(file_path) or "__pycache__" in file_path:
                    continue

                # Apply file pattern filter
                if file_pattern:
                    if case_sensitive:
                        if not fnmatch.fnmatch(file_path, file_pattern):
                            continue
                    elif not fnmatch.fnmatch(file_path.lower(), file_pattern.lower()):
                        continue

                files_to_search.append(file_path)

        # Prepare search pattern
        if regex:
            try:
                flags = 0 if case_sensitive else re.IGNORECASE
                pattern = re.compile(query, flags)
            except re.error as e:
                return {"matches": [], "files_searched": 0, "total_matches": 0, "error": f"Invalid regex: {e}"}
        else:
            search_query = query if case_sensitive else query.lower()

        matches = []
        files_with_matches = []
        total_matches = 0

        for file_path in files_to_search:
            abs_path = os.path.join(self.local_path, file_path)
            try:
                with open(abs_path, encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()

                file_matches = []
                for line_num, line in enumerate(lines, 1):
                    line_content = line.rstrip("\n\r")

                    # Search in line
                    if regex:
                        match = pattern.search(line_content)
                        if match:
                            match_start, match_end = match.span()
                        else:
                            continue
                    else:
                        search_line = line_content if case_sensitive else line_content.lower()
                        if search_query in search_line:
                            if case_sensitive:
                                match_start = line_content.find(query)
                            else:
                                match_start = search_line.find(search_query)
                            match_end = match_start + len(query)
                        else:
                            continue

                    # Get context lines
                    context_before = []
                    context_after = []

                    for i in range(max(0, line_num - context_lines - 1), line_num - 1):
                        context_before.append(lines[i].rstrip("\n\r"))

                    for i in range(line_num, min(len(lines), line_num + context_lines)):
                        context_after.append(lines[i].rstrip("\n\r"))

                    file_matches.append({
                        "file": file_path,
                        "line_number": line_num,
                        "line_content": line_content,
                        "context_before": context_before,
                        "context_after": context_after,
                        "match_start": match_start,
                        "match_end": match_end,
                    })

                    total_matches += 1

                if file_matches:
                    if files_only:
                        files_with_matches.append({
                            "path": file_path,
                            "match_count": len(file_matches),
                        })
                    else:
                        matches.extend(file_matches)

                # Limit results
                if len(matches) >= max_results and not files_only:
                    break
                if len(files_with_matches) >= max_results and files_only:
                    break

            except (OSError, UnicodeDecodeError):
                continue

        if files_only:
            return {
                "files": files_with_matches[:max_results],
                "total_files": len(files_with_matches),
                "total_matches": total_matches,
            }
        return {
            "matches": matches[:max_results],
            "files_searched": len(files_to_search),
            "total_matches": total_matches,
            "truncated": total_matches > max_results,
        }

    def search_symbols(
        self,
        symbol_name: str,
        symbol_type: str = "any",
        language: str | None = None,
        directory: str | None = None,
        definition_only: bool = False,
        max_results: int = 50,
    ) -> dict[str, Any]:
        """Language-aware symbol search"""
        # Normalize LLM parameters
        language = normalize_llm_param(language)
        directory = normalize_llm_param(directory)

        directory = normalise_file_path(directory) if directory else ""
        search_dir = os.path.join(self.local_path, directory)

        if not os.path.isdir(search_dir):
            return {"symbols": [], "total_found": 0, "error": f"Directory '{directory}' does not exist"}

        # Language-specific patterns
        patterns = {
            "function": {
                "python": [
                    rf"def\s+{re.escape(symbol_name)}\s*\(",
                    rf"async\s+def\s+{re.escape(symbol_name)}\s*\(",
                ],
                "javascript": [
                    rf"function\s+{re.escape(symbol_name)}\s*\(",
                    rf"const\s+{re.escape(symbol_name)}\s*=\s*\(",
                    rf"let\s+{re.escape(symbol_name)}\s*=\s*\(",
                    rf"var\s+{re.escape(symbol_name)}\s*=\s*\(",
                    rf"{re.escape(symbol_name)}\s*:\s*function\s*\(",
                    rf"{re.escape(symbol_name)}\s*:\s*\([^)]*\)\s*=>",
                ],
                "typescript": [
                    rf"function\s+{re.escape(symbol_name)}\s*\(",
                    rf"const\s+{re.escape(symbol_name)}\s*=\s*\(",
                    rf"let\s+{re.escape(symbol_name)}\s*=\s*\(",
                    rf"{re.escape(symbol_name)}\s*:\s*\([^)]*\)\s*=>",
                ],
            },
            "class": {
                "python": [rf"class\s+{re.escape(symbol_name)}\s*\("],
                "javascript": [rf"class\s+{re.escape(symbol_name)}\s*\{{"],
                "typescript": [rf"class\s+{re.escape(symbol_name)}\s*\{{", rf"interface\s+{re.escape(symbol_name)}\s*\{{"],
            },
            "import": {
                "python": [rf"from\s+[^import]*import\s+.*{re.escape(symbol_name)}", rf"import\s+.*{re.escape(symbol_name)}"],
                "javascript": [rf"import\s+.*{re.escape(symbol_name)}", rf"from\s+.*import\s+.*{re.escape(symbol_name)}"],
                "typescript": [rf"import\s+.*{re.escape(symbol_name)}", rf"from\s+.*import\s+.*{re.escape(symbol_name)}"],
            },
            "variable": {
                "python": [rf"{re.escape(symbol_name)}\s*="],
                "javascript": [rf"const\s+{re.escape(symbol_name)}\s*=", rf"let\s+{re.escape(symbol_name)}\s*=", rf"var\s+{re.escape(symbol_name)}\s*="],
                "typescript": [rf"const\s+{re.escape(symbol_name)}\s*=", rf"let\s+{re.escape(symbol_name)}\s*="],
            },
        }

        # File extensions by language
        extensions = {
            "python": [".py"],
            "javascript": [".js", ".jsx"],
            "typescript": [".ts", ".tsx"],
        }

        # Get search patterns
        search_patterns = []
        if symbol_type == "any":
            for stype in patterns:
                if language and language in patterns[stype]:
                    search_patterns.extend(patterns[stype][language])
                elif not language:
                    for lang_patterns in patterns[stype].values():
                        search_patterns.extend(lang_patterns)
        elif symbol_type in patterns:
            if language and language in patterns[symbol_type]:
                search_patterns.extend(patterns[symbol_type][language])
            elif not language:
                for lang_patterns in patterns[symbol_type].values():
                    search_patterns.extend(lang_patterns)

        # If no definition patterns and not definition_only, add usage pattern
        if not definition_only:
            search_patterns.append(rf"\b{re.escape(symbol_name)}\b")

        # Get files to search
        files_to_search = []
        for root, _, filenames in os.walk(search_dir):
            rel_root = os.path.relpath(root, self.local_path)
            rel_root = "" if rel_root == "." else rel_root
            if self._is_ignored(rel_root):
                continue
            for filename in filenames:
                # Filter by language if specified
                if language and language in extensions:
                    if not any(filename.endswith(ext) for ext in extensions[language]):
                        continue
                elif not language:
                    # Search common code files
                    if not any(filename.endswith(ext) for ext in [".py", ".js", ".jsx", ".ts", ".tsx", ".vue", ".go", ".java", ".cpp", ".c", ".h"]):
                        continue

                rel_root = os.path.relpath(root, self.local_path)
                rel_root = "" if rel_root == "." else rel_root
                file_path = normalise_file_path(os.path.join(rel_root, filename))

                if ".git" in file_path or self._is_ignored(file_path) or "__pycache__" in file_path:
                    continue

                files_to_search.append(file_path)

        symbols = []
        definitions = 0
        usages = 0

        for file_path in files_to_search:
            abs_path = os.path.join(self.local_path, file_path)

            # Determine language from file extension
            file_lang = None
            if file_path.endswith(".py"):
                file_lang = "python"
            elif file_path.endswith((".js", ".jsx")):
                file_lang = "javascript"
            elif file_path.endswith((".ts", ".tsx")):
                file_lang = "typescript"

            try:
                with open(abs_path, encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()

                for line_num, line in enumerate(lines, 1):
                    line_content = line.rstrip("\n\r")

                    for pattern in search_patterns:
                        try:
                            match = re.search(pattern, line_content, re.IGNORECASE)
                            if match:
                                # Determine if this is a definition or usage
                                is_definition = any(def_word in pattern for def_word in ["def ", "class ", "function ", "const ", "let ", "var ", "interface "])

                                # Get context
                                context = []
                                start_line = max(0, line_num - 2)
                                end_line = min(len(lines), line_num + 1)
                                for i in range(start_line, end_line):
                                    context.append(lines[i].rstrip("\n\r"))

                                symbol_info = {
                                    "name": symbol_name,
                                    "type": symbol_type if symbol_type != "any" else ("function" if "def " in pattern or "function " in pattern else "unknown"),
                                    "file": file_path,
                                    "line_number": line_num,
                                    "definition": line_content,
                                    "context": context,
                                    "is_definition": is_definition,
                                    "language": file_lang or "unknown",
                                }

                                symbols.append(symbol_info)

                                if is_definition:
                                    definitions += 1
                                else:
                                    usages += 1

                                break  # Only match once per line
                        except re.error:
                            continue  # Skip invalid regex patterns

                if len(symbols) >= max_results:
                    break

            except (OSError, UnicodeDecodeError):
                continue

        # Sort: definitions first, then usages
        symbols.sort(key=lambda x: (not x["is_definition"], x["file"], x["line_number"]))

        return {
            "symbols": symbols[:max_results],
            "total_found": len(symbols),
            "definitions": definitions,
            "usages": usages,
        }

    def read_file_lines(
        self,
        file_path: str,
        start_line: int | None = None,
        end_line: int | None = None,
        around_line: int | None = None,
        context_lines: int = 10,
        show_line_numbers: bool = True,
        max_lines: int | None = None,
    ) -> dict[str, Any]:
        """Enhanced file reading with line range support"""
        file_path = normalise_file_path(file_path)
        if self._is_ignored(file_path):
            return {"error": f"File '{file_path}' is ignored", "content": "", "lines_shown": "", "total_lines": 0}
        abs_path = os.path.join(self.local_path, file_path)

        if not os.path.exists(abs_path):
            return {"error": f"File '{file_path}' does not exist", "content": "", "lines_shown": "", "total_lines": 0}

        try:
            with open(abs_path, encoding="utf-8") as f:
                lines = f.readlines()

            total_lines = len(lines)

            # Determine line range
            if around_line is not None:
                start_line = max(1, around_line - context_lines)
                end_line = min(total_lines, around_line + context_lines)
            elif start_line is not None or end_line is not None:
                start_line = start_line or 1
                end_line = end_line or total_lines
            else:
                start_line = 1
                end_line = total_lines

            # Apply max_lines limit
            if max_lines and (end_line - start_line + 1) > max_lines:
                end_line = start_line + max_lines - 1

            # Ensure valid range
            start_line = max(1, min(start_line, total_lines))
            end_line = max(start_line, min(end_line, total_lines))

            # Extract lines
            selected_lines = lines[start_line-1:end_line]

            if show_line_numbers:
                content_lines = []
                for i, line in enumerate(selected_lines, start_line):
                    content_lines.append(f"{i:4d}→{line.rstrip()}")
                content = "\n".join(content_lines)
            else:
                content = "".join(selected_lines).rstrip()

            lines_shown = f"{start_line}-{end_line}" if start_line != end_line else str(start_line)
            truncated = max_lines and (end_line - start_line + 1) >= max_lines and end_line < total_lines

            return {
                "content": content,
                "file_path": file_path,
                "lines_shown": lines_shown,
                "total_lines": total_lines,
                "truncated": truncated,
            }

        except UnicodeDecodeError:
            return {"error": f"File '{file_path}' contains binary data or unsupported encoding", "content": "", "lines_shown": "", "total_lines": 0}
        except Exception as e:
            return {"error": f"Error reading file '{file_path}': {e!s}", "content": "", "lines_shown": "", "total_lines": 0}

    def edit_file_lines(
        self,
        file_path: str,
        content: str | None = None,
        line_number: int | None = None,
        start_line: int | None = None,
        end_line: int | None = None,
        insert_at_line: int | None = None,
        append_after_line: int | None = None,
        new_content: str | None = None,
        preserve_indentation: bool = True,
    ) -> dict[str, Any]:
        """Enhanced file editing with line-based operations"""
        file_path = normalise_file_path(file_path)
        if self._is_ignored(file_path):
            return {"success": False, "error": f"File '{file_path}' is ignored"}
        abs_path = os.path.join(self.local_path, file_path)

        # Handle legacy full-content edit
        if content is not None:
            try:
                os.makedirs(os.path.dirname(abs_path), exist_ok=True)
                with open(abs_path, "w", encoding="utf-8") as f:
                    f.write(content)
                self._staged_changes[file_path] = {"action": "edit", "content": content}
                return {
                    "success": True,
                    "file_path": file_path,
                    "operation": "full_edit",
                    "lines_modified": "all",
                }
            except Exception as e:
                return {"success": False, "error": f"Error writing file: {e!s}"}

        # Line-based operations require new_content
        if not new_content:
            return {"success": False, "error": "new_content is required for line-based operations"}

        # Read existing file
        if not os.path.exists(abs_path):
            return {"success": False, "error": f"File '{file_path}' does not exist"}

        try:
            with open(abs_path, encoding="utf-8") as f:
                lines = f.readlines()
        except Exception as e:
            return {"success": False, "error": f"Error reading file: {e!s}"}

        original_lines = lines.copy()
        new_content_lines = new_content.split("\n")

        # Handle different edit operations
        if line_number is not None:
            # Edit single line
            if line_number < 1 or line_number > len(lines):
                return {"success": False, "error": f"Line number {line_number} is out of range (1-{len(lines)})"}

            old_content = lines[line_number - 1].rstrip("\n\r")

            # Preserve indentation if requested
            if preserve_indentation and old_content.strip():
                indent = len(old_content) - len(old_content.lstrip())
                if new_content_lines[0].strip():  # Don't indent empty lines
                    new_content_lines[0] = " " * indent + new_content_lines[0].lstrip()

            lines[line_number - 1] = new_content_lines[0] + "\n"
            operation = "line_edit"
            lines_modified = str(line_number)

        elif start_line is not None and end_line is not None:
            # Edit range of lines
            if start_line < 1 or end_line > len(lines) or start_line > end_line:
                return {"success": False, "error": f"Invalid line range {start_line}-{end_line}"}

            old_content = "".join(lines[start_line-1:end_line]).rstrip("\n\r")

            # Preserve indentation of first line if requested
            if preserve_indentation and lines[start_line-1].strip():
                indent = len(lines[start_line-1]) - len(lines[start_line-1].lstrip())
                for i, line in enumerate(new_content_lines):
                    if line.strip():  # Don't indent empty lines
                        new_content_lines[i] = " " * indent + line.lstrip()

            # Replace the range
            new_lines_with_newlines = [line + "\n" for line in new_content_lines]
            lines[start_line-1:end_line] = new_lines_with_newlines
            operation = "range_edit"
            lines_modified = f"{start_line}-{end_line}"

        elif insert_at_line is not None:
            # Insert new lines at specific position
            if insert_at_line < 1 or insert_at_line > len(lines) + 1:
                return {"success": False, "error": f"Insert position {insert_at_line} is out of range"}

            # Preserve indentation of surrounding lines if requested
            if preserve_indentation and insert_at_line <= len(lines) and lines[insert_at_line-1].strip():
                indent = len(lines[insert_at_line-1]) - len(lines[insert_at_line-1].lstrip())
                for i, line in enumerate(new_content_lines):
                    if line.strip():
                        new_content_lines[i] = " " * indent + line.lstrip()

            new_lines_with_newlines = [line + "\n" for line in new_content_lines]
            lines[insert_at_line-1:insert_at_line-1] = new_lines_with_newlines
            operation = "insert"
            lines_modified = f"inserted at {insert_at_line}"
            old_content = ""

        elif append_after_line is not None:
            # Append after specific line
            if append_after_line < 0 or append_after_line > len(lines):
                return {"success": False, "error": f"Append position {append_after_line} is out of range"}
            
            # Preserve indentation if requested
            if preserve_indentation and append_after_line > 0 and lines[append_after_line-1].strip():
                indent = len(lines[append_after_line-1]) - len(lines[append_after_line-1].lstrip())
                for i, line in enumerate(new_content_lines):
                    if line.strip():
                        new_content_lines[i] = " " * indent + line.lstrip()

            new_lines_with_newlines = [line + "\n" for line in new_content_lines]
            lines[append_after_line:append_after_line] = new_lines_with_newlines
            operation = "append"
            lines_modified = f"appended after {append_after_line}"
            old_content = ""
        else:
            return {"success": False, "error": "Must specify line_number, start_line/end_line, insert_at_line, or append_after_line"}

        # Write the modified file
        try:
            with open(abs_path, "w", encoding="utf-8") as f:
                f.writelines(lines)

            final_content = "".join(lines)
            self._staged_changes[file_path] = {"action": "edit", "content": final_content}

            return {
                "success": True,
                "file_path": file_path,
                "operation": operation,
                "lines_modified": lines_modified,
                "changes": {
                    "old_content": old_content if "old_content" in locals() else "",
                    "new_content": new_content,
                    "line_number": line_number or start_line,
                },
            }

        except Exception as e:
            return {"success": False, "error": f"Error writing file: {e!s}"}

    def commit(self, message: str):
        """Only commit"""
        repo = self.local_repo
        repo.git.add(A=True)
        cognix_actor = Actor("CognixWorker", "CognixWorker@users.noreply.github.com")
        commit = repo.index.commit(message, author=cognix_actor, committer=cognix_actor)

        return commit

    def generate_commit(self, message: str) -> Optional[str]:
        """
        :Description:
            Generates commit and returns commit sha.
        """
        try:
            commit = self.commit(message)
            commit_sha = commit.hexsha

            print(f"✓ Commit created: {commit_sha[:7]}")
            return commit_sha
        except Exception as e:
            return None
        
    def push(self, force: bool = False) -> Tuple[bool, str]:
        """Push whatever to Github"""
        try:
            print(f"\n→ Pushing commit to GitHub...")
            repo = self.local_repo
            origin = repo.remote(name="origin")
            push_info = origin.push(self.branch, force=force)
            # optional: update your vectors after successful push
            #self.update_vectors()
            print("Push info ", push_info)

            # if push_info[0].flags & git.PushInfo.ERROR:
            #     return False, f"Git push failed: {push_info[0].summary}"
            
            print("✓ Pushed to GitHub")
            print("  GitHub Action will now deploy the pre-built image")
            return True, "Changes pushed successfully and deployment triggered"
        except Exception as e:
            return False, f"Git push failed: {str(e)}"
    
    def create_snapshot(self) -> bytes:
        """
        Create a tar.gz snapshot of the repository for WebContainer.
        Returns binary data that can be sent to frontend.
        """
        snapshot_buffer = io.BytesIO()
        
        with tarfile.open(fileobj=snapshot_buffer, mode='w:gz') as tar:
            # Add all files except ignored ones
            for root, dirs, files in os.walk(self.local_path):
                # Remove ignored directories from the walk
                dirs[:] = [d for d in dirs if not self._is_ignored(d)]
                
                for file in files:
                    file_path = os.path.join(root, file)
                    rel_path = os.path.relpath(file_path, self.local_path)
                    
                    if self._is_ignored(rel_path):
                        continue
                    
                    # Add file to tar
                    tar.add(file_path, arcname=rel_path)
        
        snapshot_buffer.seek(0)
        return snapshot_buffer.read()
    
    def create_snapshot_dict(self) -> dict:
        """
        Alternative: Create a dictionary representation for WebContainer.
        This matches the FileSystemTree format WebContainer expects.
        """
        files = {}
        
        for root, dirs, filenames in os.walk(self.local_path):
            # Remove ignored directories
            dirs[:] = [d for d in dirs if not self._is_ignored(d)]
            
            for filename in filenames:
                file_path = os.path.join(root, filename)
                rel_path = os.path.relpath(file_path, self.local_path)
                
                if self._is_ignored(rel_path):
                    continue
                
                # Read file content
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    # Build nested dict structure
                    parts = rel_path.split(os.sep)
                    current = files
                    
                    for part in parts[:-1]:
                        if part not in current:
                            current[part] = {'directory': {}}
                        current = current[part]['directory']
                    
                    # Add file
                    current[parts[-1]] = {
                        'file': {
                            'contents': content
                        }
                    }
                except:
                    # Skip binary files
                    continue
        
        return files

    async def create_webcontainer_snapshot(self) -> Optional[str]:
        """
        Create WebContainer snapshot from current repository state
        
        Returns:
            Storage path of snapshot, or None if failed
        """
        try:
            # Collect all repository files (excluding ignored paths)
            file_tree = {}
            
            for root, dirs, files in os.walk(self.local_path):
                # Remove ignored directories from walk
                dirs[:] = [d for d in dirs if not self._is_ignored(d)]
                
                for filename in files:
                    file_path = os.path.join(root, filename)
                    rel_path = os.path.relpath(file_path, self.local_path)
                    
                    if self._is_ignored(rel_path):
                        continue
                    
                    # Read file content
                    try:
                        # Special handling for package.json (parse as JSON)
                        if filename == 'package.json':
                            with open(file_path, 'r', encoding='utf-8') as f:
                                file_tree[rel_path] = json.loads(f.read())
                        else:
                            with open(file_path, 'r', encoding='utf-8') as f:
                                file_tree[rel_path] = f.read()
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        # Skip binary files and invalid JSON
                        continue
            
            # Create snapshot using SnapshotManager
            snapshot_manager = SnapshotManager(self.project_id)
            storage_path = await snapshot_manager.create_and_save_snapshot(file_tree)
            
            return storage_path
            
        except Exception as e:
            self.logger.error(
                func_name="create_webcontainer_snapshot",
                msg=f"Failed to create WebContainer snapshot: {e}"
            )
            return None

    def get_default_source_mounts(self) -> dict:
        """
        :Description:
            Get default volume mounts for source files during build.
            Mounts source directories and config files, but NOT node_modules or .next
            
        :Returns:
            Dictionary of volume mounts {host_path: {"bind": container_path, "mode": "ro"}}
        """
        abs_repo_path = os.path.abspath(self.local_path)
        
        # Define paths to mount (relative to repo root)
        # These are read-only since we're just using them for build
        mount_items = [
            # Source directories
            "src",
            "public",

            # Config files (try multiple extensions)
            "next.config.ts",
            "postcss.config.mjs",
            "tsconfig.json",
            
            # Supabase (if exists)
            "supabase",
        ]
        
        # Build volumes dict, only including paths that exist
        volumes = {}
        for item in mount_items:
            host_path = os.path.join(abs_repo_path, item)
            if os.path.exists(host_path):
                container_path = f"/app/{item}"
                volumes[host_path] = {"bind": container_path, "mode": "ro"}
                self.logger.info(func_name="_get_default_source_mounts", msg=f"Will mount: {item}")
            else:
                self.logger.info(func_name="_get_default_source_mounts", msg=f"Skipping (not found): {item}")
        
        # IMPORTANT: Don't mount these (they should come from image):
        # - node_modules (from npm install)
        # - .next (build output, needs to be in container layer)
        # - package.json (use image's version that matches node_modules)
        # - package-lock.json (use image's version)
        
        return volumes

    def get_docker_image(self) -> str:
        """
        :Description:
            Retrieve docker image that is maintained locally using latest tag, if none exists
            builds the image with the Dockerfile in user repo. 
        """
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{self.dokku_app_name}"
        latest_tag = f"{repo_name}:latest"
        
        # Check local existence
        if does_image_exist(latest_tag):
            self.logger.info(func_name="get_docker_image", msg=f"Using existing local :latest image {latest_tag}")
            return latest_tag

        self.logger.info(func_name="get_docker_image", msg=f"🛠️ Building new local :latest image {latest_tag}...")

        abs_repo_path = os.path.abspath(self.local_path)
        dockerfile_path = os.path.join(abs_repo_path, "Dockerfile")
        if not os.path.exists(dockerfile_path):
            self.logger.error(func_name="get_docker_image", msg=f"Dockerfile not found at {dockerfile_path}")
            raise FileNotFoundError(f"Dockerfile not found at {dockerfile_path}")
        
        success, logs = self.docker_build(latest_tag)
        if not success:
            self.logger.error(func_name="get_docker_image", msg=f"Failed to build :latest image\n{logs}")
            raise Exception(f"Failed to build :latest image\n{logs}")

        self.logger.info(func_name="get_docker_image", msg=f"✓ Local image built successfully {latest_tag}")
        return latest_tag

    async def get_docker_image_async(self) -> str:
        """Async version of get_docker_image"""
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{self.dokku_app_name}"
        latest_tag = f"{repo_name}:latest"
        
        # Check local existence
        # does_image_exist is sync but fast (docker API call). 
        # If necessary, wrap it too. For now assume it's fast enough or wrap in thread.
        exists = await run_in_threadpool(does_image_exist, latest_tag)
        if exists:
            self.logger.info(func_name="get_docker_image", msg=f"Using existing local :latest image {latest_tag}")
            return latest_tag

        self.logger.info(func_name="get_docker_image", msg=f"🛠️ Building new local :latest image {latest_tag}...")

        abs_repo_path = os.path.abspath(self.local_path)
        dockerfile_path = os.path.join(abs_repo_path, "Dockerfile")
        if not os.path.exists(dockerfile_path):
            self.logger.error(func_name="get_docker_image", msg=f"Dockerfile not found at {dockerfile_path}")
            raise FileNotFoundError(f"Dockerfile not found at {dockerfile_path}")
        
        success, logs = await self.docker_build_async(latest_tag)
        if not success:
            self.logger.error(func_name="get_docker_image", msg=f"Failed to build :latest image\n{logs}")
            raise Exception(f"Failed to build :latest image\n{logs}")

        self.logger.info(func_name="get_docker_image", msg=f"✓ Local image built successfully {latest_tag}")
        return latest_tag


    def get_dev_image(self) -> str:
        """
        Get/build the development image (:latest tag) using Dockerfile.dev.
        
        Contains full node_modules + all config files for development tasks.
        Used for: npm install, npm run build (testing), linting, etc.
        
        Returns the image tag (e.g., "cognixworker/preview-repo:latest")
        """
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{self.dokku_app_name}"
        dev_tag = f"{repo_name}:latest"
        
        # ✅ Simple check - if image exists, use it
        if does_image_exist(dev_tag):
            self.logger.info(
                func_name="get_dev_image",
                msg=f"✅ Using existing dev image {dev_tag}"
            )
            return dev_tag
        
        # Build dev image using Dockerfile.dev
        self.logger.info(
            func_name="get_dev_image",
            msg=f"🛠️ Building dev image {dev_tag} using dockerfile.dev..."
        )
        
        abs_repo_path = os.path.abspath(self.local_path)
        dockerfile_dev_path = os.path.join(abs_repo_path, "dockerfile.dev")
        
        if not os.path.exists(dockerfile_dev_path):
            raise FileNotFoundError(
                f"dockerfile.dev not found at {dockerfile_dev_path}\n"
                f"Please create dockerfile.dev in your repository root."
            )
        
        # Build using Dockerfile.dev
        success, logs = self.docker_build(dev_tag, dockerfile="dockerfile.dev")
        
        if not success:
            raise Exception(f"Failed to build dev image:\n{logs}")
        
        self.logger.info(
            func_name="get_dev_image",
            msg=f"✓ Dev image built: {dev_tag}"
        )
        
        return dev_tag

    async def get_dev_image_async(self) -> str:
        """Async version of get_dev_image"""
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{self.dokku_app_name}"
        dev_tag = f"{repo_name}:latest"
        
        exists = await run_in_threadpool(does_image_exist, dev_tag)
        if exists:
            self.logger.info(
                func_name="get_dev_image",
                msg=f"✅ Using existing dev image {dev_tag}"
            )
            return dev_tag
        
        self.logger.info(
            func_name="get_dev_image",
            msg=f"🛠️ Building dev image {dev_tag} using dockerfile.dev..."
        )
        
        abs_repo_path = os.path.abspath(self.local_path)
        dockerfile_dev_path = os.path.join(abs_repo_path, "dockerfile.dev")
        
        if not os.path.exists(dockerfile_dev_path):
            raise FileNotFoundError(
                f"dockerfile.dev not found at {dockerfile_dev_path}\n"
                f"Please create dockerfile.dev in your repository root."
            )
        
        success, logs = await self.docker_build_async(dev_tag, dockerfile="dockerfile.dev")
        
        if not success:
            raise Exception(f"Failed to build dev image:\n{logs}")
        
        self.logger.info(
            func_name="get_dev_image",
            msg=f"✓ Dev image built: {dev_tag}"
        )
        
        return dev_tag



    def build_production_image(self, commit_sha: str, buildargs: dict[str, str]) -> Tuple[bool, str]:
        """
        Build a production image tagged with the git commit SHA.
        
        This uses the multi-stage Dockerfile to create an optimized production image
        with only the standalone .next output and minimal runtime dependencies.
        
        Args:
            commit_sha: Git commit SHA to use as the image tag
            buildargs: Build arguments (env vars) for the Docker build
        
        Returns:
            Tuple of (success: bool, logs: str)
        """
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{self.dokku_app_name}"
        prod_tag = f"{repo_name}:{commit_sha}"
        
        self.logger.info(
            func_name="build_production_image",
            msg=f"Building production image: {prod_tag}"
        )
        
        # Build the production image using the multi-stage Dockerfile
        # This will run the full build process and create the slim runner stage
        success, logs = self.docker_build(prod_tag, buildargs)
        
        if not success:
            return False, f"Production build failed:\n{logs}"
        
        self.logger.info(
            func_name="build_production_image",
            msg=f"✓ Production image built: {prod_tag}"
        )
        
        return True, logs


    def run_docker_command(self, command: str, build_args: dict[str, str], image: str, volumes: Optional[dict] = None, 
    commit_image: bool = False , timeout: int = 400, retries: int = 2, use_default_mounts: bool = False) -> tuple[bool, str, Optional[docker.models.containers.Container]]:
        """
        :Description:
            Runs docker commands in local image container.
            
            By default, runs with no mounts (uses files in image).
            Set use_default_mounts=True to mount source files for builds.
        
        :Args:
            command -> Command to run in the docker container. 
            build_args -> List of env secrets.
            image -> Docker image to use
            volumes -> Custom volume mounts (overrides default mounts if provided)
            commit_image -> Whether to commit container after successful run
            timeout -> Command timeout in seconds
            retries -> Number of retry attempts
            use_default_mounts -> If True and volumes=None, mount default source files
        """
        self.logger.info(func_name="run_docker_command", msg=f"Running docker command in image:: {image} with command:: {command}")
        
        if client is None:
             self.logger.error(func_name="run_docker_command", msg="Docker daemon is not available")
             return False, "Docker daemon is not available. Please ensure Docker is running.", None

        for attempt in range(retries):
            self.logger.info(func_name="run_docker_command", msg=f"Attempt {attempt + 1}/{retries}")
            logs = ""
            container = None

            try:
                # image = self.project_id
                # if does_image_exist(image):
                #     container_image = image
                # elif does_image_exist(DEFAULT_BASE_IMAGE_NAME):
                #     container_image = DEFAULT_BASE_IMAGE_NAME
                # else:
                #     container_image = FALLBACK_IMAGE_NAME
                # Before calling run_docker_command, check what's in the image
                
                abs_repo_path = os.path.abspath(self.local_path)
                root_files = self.get_files_in_directory("", True)
                #Mount files individually
                #volumes = {f"{abs_repo_path}/{path}": {"bind": f"/app/{path}", "mode": "rw"} for path in root_files if path != ".git" and not self._is_ignored(path)}
                
                # volumes = {
                #     abs_repo_path: {"bind": "/app", "mode": "rw"},
                # }
                # Determine which volumes to use
                if volumes is not None:
                    # Use provided custom volumes
                    final_volumes = volumes
                    self.logger.info(func_name="run_docker_command", msg="Using custom volume mounts")
                elif use_default_mounts:
                    # Use default source file mounts
                    final_volumes = self.get_default_source_mounts()
                    self.logger.info(func_name="run_docker_command", msg=f"Using default source mounts: {list(final_volumes.keys())}")
                else:
                    # No mounts - use files in image
                    final_volumes = {}
                    self.logger.info(func_name="run_docker_command", msg="Running with no mounts (using image files)")

                container = client.containers.run(
                    image,
                    command,
                    volumes=final_volumes,
                    environment=build_args,
                    detach=True,
                    # tty=True,
                    stdout=True,
                    stderr=True,
                )

                exit_code = container.wait(timeout=timeout)["StatusCode"]
                self.logger.info(func_name="run_docker_command", msg=f"Exit code: {exit_code}")
                logs = strip_logs(container.logs(stdout=True, stderr=True).decode("utf-8"))
                self.logger.info(func_name="run_docker_command", msg=f"Logs: {logs}")
                if exit_code != 0:
                    return False, logs, container

                if commit_image:
                    repo, tag = image.split(":")
                    self.logger.info(func_name="run_docker_command", msg=f" Committing container as {repo}:{tag}")
                    committed_image = container.commit(repository=repo, tag=tag)
                    self.logger.info(func_name="run_docker_command", msg=f"✓ Committed to {repo}:{tag} ({committed_image.id})")

                    client.images.prune(filters={"dangling": True})
                    self.logger.info(func_name="run_docker_command", msg=f"✓ Dangling Images Pruned")
                    return True, logs, container
 
                    
                # Return container instance so it can be committed externally if needed
                return True, logs, container

            except requests.exceptions.ReadTimeout:
                # Container timed out
                logs = strip_logs(container.logs(stdout=True, stderr=True).decode("utf-8"))
                timeout_msg = f"TIMEOUT: Container execution timed out after {timeout} seconds (attempt {attempt + 1}/{retries})\n{logs}"

                # If this is the last attempt, return failure
                if attempt == retries - 1:
                    return False, timeout_msg, container

                # Otherwise, continue to next retry
                print(timeout_msg)
                continue
            except docker.errors.APIError as e:
                print("Error (run_docker_command) - API Error", e)
                return True, "Unable to reach docker.", container
            except Exception as e:
                self.logger.error(func_name="run_docker_command", msg=f"{e}")
                return False, logs + str(e), container
            # finally:
                # if container is not None:
                #     container.remove(force=True)
             
        # This should never be reached, but just in case
        return False, "Unexpected error: retry loop completed without return", None
    
    async def run_docker_command_async(self, command: str, build_args: dict[str, str], image: str, volumes: Optional[dict] = None, 
    commit_image: bool = False , timeout: int = 400, retries: int = 2, use_default_mounts: bool = False) -> tuple[bool, str, Optional[docker.models.containers.Container]]:
        """Async wrapper for run_docker_command"""
        return await run_in_threadpool(
            self.run_docker_command, 
            command=command, 
            build_args=build_args, 
            image=image, 
            volumes=volumes, 
            commit_image=commit_image, 
            timeout=timeout, 
            retries=retries, 
            use_default_mounts=use_default_mounts
        )

    def docker_build(
        self, 
        image_name: str, 
        buildargs: dict[str, str] = {}, 
        dockerfile: str = "Dockerfile"
    ) -> tuple[bool, str]:
        """
        Build docker image using specified Dockerfile.
        
        Args:
            image_name: Tag for the built image
            buildargs: Build arguments (env vars)
            dockerfile: Name of Dockerfile to use (default: "Dockerfile")
        """
        logs = ""
        abs_repo_path = os.path.abspath(self.local_path)
        dockerfile_path = os.path.join(abs_repo_path, dockerfile)
        
        if not os.path.exists(dockerfile_path):
            raise FileNotFoundError(f"Dockerfile not found: {dockerfile_path}")
        
        if client is None:
            return False, "Docker daemon is not available. Please ensure Docker is running."
        
        try:
            for line in client.api.build(
                path=abs_repo_path,
                tag=image_name,
                dockerfile=dockerfile,  # ← Specify which Dockerfile to use
                rm=True,
                decode=True,
                buildargs=buildargs
            ):
                if "stream" in line:
                    logs += line["stream"]
                    print(line["stream"].strip())
                elif "error" in line:
                    logs += line["error"]
                    raise Exception(f"Docker build error: {line['error']}")
            
            return True, logs
        except Exception as e:
            return False, logs + str(e)

    async def docker_build_async(self, image_name: str, buildargs: dict[str, str] = {}, dockerfile: str = "Dockerfile") -> tuple[bool, str]:
        """Async wrapper for docker_build"""
        return await run_in_threadpool(self.docker_build, image_name, buildargs, dockerfile)

    def build_docker_image(
        self, 
        commit_msg: str, 
        buildargs: dict[str, str]
    ) -> Tuple[bool, str, Optional[str]]:
        """
        Build and push production Docker image.
        
        New simplified flow:
        1. Create git commit (get SHA)
        2. Build production image using Dockerfile (includes npm run build)
        3. Push to Docker Hub
        4. Cleanup local image
        
        The production Dockerfile handles the entire build process internally.
        """
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{self.dokku_app_name}"
        
        print("="*60)
        print("PHASE 1: CREATE GIT COMMIT")
        print("="*60)
        
        try:
            if not self.has_changes():
                return True, "No changes to deploy", None
            
            commit = self.commit(commit_msg)
            commit_sha = commit.hexsha
            prod_tag = f"{repo_name}:{commit_sha}"
            
            print(f"✓ Commit created: {commit_sha[:7]}")
            self.logger.info(
                func_name="build_docker_image",
                msg=f"✓ Commit: {commit_sha[:7]}"
            )
            
        except Exception as e:
            return False, f"Commit failed: {str(e)}", None
        
        print("\n" + "="*60)
        print("PHASE 2: BUILD PRODUCTION IMAGE")
        print("="*60)
        
        # Build production image using main Dockerfile
        # This runs npm install + npm run build internally
        self.logger.info(
            func_name="build_docker_image",
            msg=f"Building production image: {prod_tag}"
        )
        
        success, logs = self.docker_build(
            image_name=prod_tag,
            buildargs=buildargs,
            dockerfile="Dockerfile"  # ← Use production Dockerfile
        )
        
        if not success:
            self.logger.error(
                func_name="build_docker_image",
                msg=f"Production build failed:\n{logs}"
            )
            return False, f"Production build failed:\n{logs}", None
        
        self.logger.info(
            func_name="build_docker_image",
            msg=f"✓ Production image built: {prod_tag}"
        )
        
        print("\n" + "="*60)
        print("PHASE 3: PUSH TO DOCKER HUB")
        print("="*60)
        
        try:
            # Login to Docker Hub
            if settings.DOCKERHUB_TOKEN:
                client.login(
                    username=settings.DOCKERHUB_USERNAME,
                    password=settings.DOCKERHUB_TOKEN
                )
                self.logger.info(
                    func_name="build_docker_image",
                    msg="✓ Docker Hub login successful"
                )
            
            # Push production image
            self.logger.info(
                func_name="build_docker_image",
                msg=f"→ Pushing {prod_tag}..."
            )
            
            push_logs = client.images.push(
                repository=repo_name,
                tag=commit_sha,
                stream=True,
                decode=True
            )
            
            for log in push_logs:
                if "errorDetail" in log:
                    raise Exception(f"Push error: {log['errorDetail']['message']}")
            
            self.logger.info(
                func_name="build_docker_image",
                msg=f"✓ Image pushed: {prod_tag}"
            )
            
            # Cleanup: remove local production image (save disk space)
            try:
                client.images.remove(image=prod_tag, force=True)
                self.logger.info(
                    func_name="build_docker_image",
                    msg=f"🧹 Removed local image: {prod_tag}"
                )
            except:
                pass
            
            # Prune dangling layers
            client.images.prune(filters={"dangling": True})
            print("🧽 Pruned dangling layers")
            
        except Exception as e:
            return False, f"Docker push failed: {str(e)}", None
        
        print("\n" + "="*60)
        print("✅ DEPLOYMENT PIPELINE COMPLETE")
        print("="*60)
    
        return True, f"Deployment successful! Image: {prod_tag}", commit_sha

    async def deploy_to_production(
        self,
        project_id: str,
        app_name: str,
        deploy_uuid: str
    ) -> Tuple[bool, str]:
        """
        :Description:
            Full production deployment pipeline:
            1. Build production Docker image with Next.js standalone output
            2. Push image to Docker Hub
            3. Tell Dokku to pull and deploy the new image
            4. Verify deployment health

        :Args:

        :Returns:
            Tuple of (success: bool, message: str)
        """
        self.logger.info(func_name="deploy_to_production", msg="🚀 Starting production deployment pipeline")
        production_image_tag = deploy_uuid
        repo_name = f"{settings.DOCKERHUB_USERNAME}/{app_name}"
        production_image = f"{repo_name}:{production_image_tag}"  # ← full tag including username

        
        #===== Phase 1 Builder Docker Image =====
        print("\n" + "="*60)
        print("PHASE 1: BUILD DOCKER IMAGE")
        print("="*60)
        
        success, logs = self.docker_build(
            image_name= production_image,
            dockerfile="Dockerfile"
        )
        
        if not success:
            self.logger.error(
                func_name="deploy_to_production",
                msg=f"Production build failed:\n{logs}"
            )
            return False, f"Production build failed:\n{logs}"
        
        self.logger.info(
            func_name="deploy_to_production",
            msg=f"✓ Production image built: {production_image}"
        )
        
        #===== Phase 2 Push Docker Image to DockerHub =====
        print("\n" + "="*60)
        print("PHASE 2: PUSH TO DOCKER HUB")
        print("="*60)
        
        try:
            # Login to Docker Hub
            if settings.DOCKERHUB_TOKEN:
                client.login(
                    username=settings.DOCKERHUB_USERNAME,
                    password=settings.DOCKERHUB_TOKEN
                )
                self.logger.info(
                    func_name="build_docker_image",
                    msg="✓ Docker Hub login successful"
                )
            
            # Push production image
            self.logger.info(
                func_name="build_docker_image",
                msg=f"→ Pushing {production_image}..."
            )
            
            print("BEFORE PUSHING REPO NAME AND TAG", repo_name, production_image)
            for img in client.images.list():
                print("IMAGE TAGS:", img.tags)

            push_logs = client.images.push(
                repository=repo_name,
                tag=production_image_tag,
                stream=True,
                decode=True
            )
            
            for log in push_logs:
                if "errorDetail" in log:
                    raise Exception(f"Push error: {log['errorDetail']['message']}")
            
            self.logger.info(
                func_name="build_docker_image",
                msg=f"✓ Image pushed: {production_image}"
            )
            
            # Cleanup: remove local production image (save disk space)
            try:
                client.images.remove(image=production_image, force=True)
                self.logger.info(
                    func_name="build_docker_image",
                    msg=f"🧹 Removed local image: {production_image}"
                )
            except:
                pass
            
            # Prune dangling layers
            client.images.prune(filters={"dangling": True})
            print("🧽 Pruned dangling layers")
            
        except Exception as e:
            return False, f"Docker push failed: {str(e)}"

        self.logger.info(func_name="deploy_to_production", msg=f"✓ Image built and pushed : ${production_image}")

        # ===== Phase 3: Tell Dokku to pull the new image and deploy ======
        self.logger.info(func_name="deploy_to_production", msg=f"→ Deploying image {production_image} to Dokku")

        deploy_success, deploy_msg = await run_in_threadpool(
            self.dokku_client.deploy_image,
            image_tag=production_image,
        )

        if not deploy_success:
            self.logger.error(func_name="deploy_to_production", msg=f"Dokku deploy failed: {deploy_msg}")
            return False, f"Production Dokku deploy failed: \n{deploy_msg}"

        self.logger.info(func_name="deploy_to_production", msg="✓ Dokku deployment triggered successfully")

        # ── Phase 3: Run Supabase migrations if configured ───────────────────────
        # try:
        #     migration_result = await self.run_supabase_migrations_cognix_hub()
        #     self.logger.info(func_name="deploy_to_production", msg=f"Migrations: {migration_result}")
        # except Exception as e:
        #     # Non-fatal — log and continue
        #     self.logger.error(func_name="deploy_to_production", msg=f"Migration error (non-fatal): {e}")

        # ── Phase 4: Health check ────────────────────────────────────────────────
        self.logger.info(func_name="deploy_to_production", msg="→ Checking deployment health…")

        healthy, error_text = await self.check_preview_health()

        if not healthy:
            self.logger.error(func_name="deploy_to_production", msg=f"Health check failed: {error_text}")
            return False, f"Deployed but health check failed:\n{error_text}"

        self.logger.info(func_name="deploy_to_production", msg="✅ Production deployment complete")

        return True, f"✅ Deployment successful! Image: {production_image}"

    async def run_supabase_migrations(self, buildargs: dict[str, str], image: str) -> str:
        """
        :Description:
            Run all pending Supabase migrations. This will apply all SQL files in the supabase/migrations directory.
            First check if supabase is configured and add access token and project ref to build arguments.
        """
        try:
            # Check if Supabase integration configured
            supabase_config = await is_supabase_configured(self.project_id)
            if not supabase_config["success"]:
                return "Unable to run migrations. The user hasn't linked Supabase yet"
            
            #Check if supabase migrations file path exists
            # migrations_path = os.path.join(self.local_path, SUPABASE_MIGRATIONS_DIR)
            # print("[run_supabase_migrations]: Checking Supabase migrations path: ", migrations_path)
            # if not os.path.exists(migrations_path) or not os.listdir(migrations_path):
            #     return "⚠️ No migration scripts found, skipping."
            
            # Check if supabase migrations file path exists ON THE HOST
            migrations_path = os.path.join(self.local_path, SUPABASE_MIGRATIONS_DIR)
            print(f"[run_supabase_migrations]: Checking host path: {migrations_path}")
            print(f"[run_supabase_migrations]: Host path exists: {os.path.exists(migrations_path)}")
            
            if os.path.exists(migrations_path):
                migration_files = os.listdir(migrations_path)
                print(f"[run_supabase_migrations]: Files on host: {migration_files}")
            else:
                print(f"[run_supabase_migrations]: ❌ Directory does not exist on host!")
                return "⚠️ Migrations directory not found on host"
            
            if not migration_files:
                return "⚠️ No migration scripts found, skipping."
            #======= Add in additional arguments for the Docker build args =======
            supabase_buildargs = buildargs.copy()  # Avoid mutating caller's dict
            supabase_buildargs["SUPABASE_ACCESS_TOKEN"] = supabase_config["access_token"]
            supabase_buildargs["SUPABASE_PROJECT_REF"] = supabase_config["project_ref"]
            
            #print("[run_supabase_migrations]: Build args before running docker commands ", supabase_buildargs)

            command = f"""/bin/sh -c "npx supabase login --token $SUPABASE_ACCESS_TOKEN --no-browser && npx supabase link --project-ref $SUPABASE_PROJECT_REF && echo 'y' | npx supabase db push" """
            
            
            # Mount ONLY migrations directory, not the entire repo
            volumes = {
                migrations_path: {"bind": "/app/supabase/migrations", "mode": "ro"}
            }

            result, logs, _ = self.run_docker_command(
                command=command,
                image=image,
                build_args=supabase_buildargs,
                commit_image=False,
                volumes=volumes
            ) 
 
            print("[run_supabase_migrations] Result from supabase migration push", result)
            print("[run_supabase_migrations] Logs: ", logs)
            return logs
            # if exit_code == 0:
            #     if "Remote database is up to date" in logs:
            #         return "⚠️ No new migrations to apply"
            #     return "✅ Migrations applied successfully"
            # else:
            #     return f"❌ Migration failed: {logs}"
        except Exception as e:
            return f"Error running migrations: {e!s}"

    async def run_supabase_migrations_cognix_hub(self) -> str:
        """
        :Description:
            
        """
        try:
            
            # Check if Supabase integration configured
            supabase_config = await is_supabase_configured(self.project_id)
            if not supabase_config["success"]:
                return "Unable to run migrations. The user hasn't linked Supabase yet"

            # Check if supabase migrations file path exists ON THE HOST
            migrations_path = os.path.join(self.local_path, SUPABASE_MIGRATIONS_DIR)
            print(f"[run_supabase_migrations]: Checking host path: {migrations_path}")
            print(f"[run_supabase_migrations]: Host path exists: {os.path.exists(migrations_path)}")
            if os.path.exists(migrations_path):
                migration_files = os.listdir(migrations_path)
                print(f"[run_supabase_migrations]: Files on host: {migration_files}")
            else:
                print(f"[run_supabase_migrations]: ❌ Directory does not exist on host!")
                return "⚠️ Migrations directory not found on host"
            
            if not migration_files:
                return "⚠️ No migration scripts found, skipping."
            
            #Check if ENV set up on dokku container 
            env_exist = await self.dokku_client.wait_for_env_ready(required_keys=["NEXT_PUBLIC_SUPABASE_URL", "NEXT_SUPABASE_SERVICE_KEY", "NEXT_PUBLIC_SUPABASE_ANON_KEY"])
            if not env_exist:
                return "Unable to run migrations. Dokku ENV variables not set up"

            self.streamer.emit_event(StreamEvent(
                type="push_supabase_migration_start",
                data={"message": "Updating Database Schema..."},
            ))

            sup_mgmt = SupabaseManagement(supabase_config["access_token"], self.project_id)
            decrypted_connection_string = await sup_mgmt.get_supabase_connection_string_from_db()

            # Execute migration command in the Dokku container
            command = f'npx supabase db push --db-url "{decrypted_connection_string}" --yes'
            
            success, output = await run_in_threadpool(
                self.dokku_client.execute_command,
                command=command,
                timeout=180,
                in_container=True,
                use_run=True
            )
            
            if success:
                self.logger.info(
                    func_name="run_supabase_migrations_v2",
                    msg="✅ Migrations applied successfully"
                )
                msg = "Supabase Database Successfully updated"
                self.streamer.emit_event(StreamEvent(
                    type="push_supabase_migration_end",
                    data={"message": msg, "success": True},
                ))
                return f"✅ Migrations applied successfully\n\n{output}"
            else:
                self.logger.error(
                    func_name="run_supabase_migrations_v2",
                    msg=f"Migration failed: {output}"
                )
                msg = f"Error pushing supabase migration scripts, migration failed."
                self.streamer.emit_event(StreamEvent(
                    type="push_supabase_migration_end",
                    data={"message": msg, "success": False, "error": msg},
                ))
                return f"❌ Migration failed:\n{output}"
                
        except Exception as e:
            self.logger.error(
                func_name="run_supabase_migrations_v2",
                msg=f"Error: {e}"
            )
            msg = f"Error pushing supabase migration scripts: {e}"
            self.streamer.emit_event(StreamEvent(
                type="push_supabase_migration_end",
                data={"message": msg, "success": False, "error": msg},
            ))
            return f"Error running migrations: {str(e)}"

    async def update_preview_container(self) -> Tuple[bool, Optional[str]]:
        """
        :Description:
            Update user project preview code on the cognix-hub-node by copying files over to the container mounted
            storage
        
        """
        # Sync code using Dokku client
        success, msg = await run_in_threadpool(
            self.dokku_client.sync_code,
            local_path=self.local_path,
            force_restart=False
        )
        print("update_preview_container result", success, msg)
        
        self.logger.info(
            func_name="update_preview_container",
            msg=f"Sync result: {success} - {msg}"
        )

        return success, msg

    async def check_preview_health(self) -> Tuple[bool, Optional[str]]:
        """
        Check if the preview container is healthy after a code sync
        by polling container logs for Next.js compilation/runtime errors.

        Returns:
            Tuple of (healthy: bool, error_text: str or None)
        """
        return await run_in_threadpool(
            self.dokku_client.check_health_after_sync
        )

    def run_typescript_check(self) -> Tuple[bool, str]:
        """
        Run tsc --noEmit on the local repo clone.
        Requires `tsc` to be installed globally on the server (npm install -g typescript).
        
        Returns:
            (passed, error_output)
        """
        try:
            result = subprocess.run(
                ["tsc", "--noEmit", "--pretty", "false"],
                cwd=self.local_path,
                capture_output=True,
                text=True,
                timeout=60
            )
            print("RUN TYPESCRIPT CHECK RESULT", result)
            if result.returncode == 0:
                self.logger.info(func_name="_run_typescript_check", msg="tsc passed with no errors")
                return True, ""

            # Combine output — tsc writes errors to stdout
            errors = (result.stdout + result.stderr).strip()

            # Truncate if very long to avoid blowing up the supervisor prompt
            max_chars = 3000
            if len(errors) > max_chars:
                errors = errors[:max_chars] + "\n\n... (truncated — fix the errors above first)"

            self.logger.info(
                func_name="_run_typescript_check",
                msg=f"tsc found errors:\n{errors}"
            )
            return False, errors

        except FileNotFoundError:
            # tsc not installed on server — skip silently
            self.logger.info(
                func_name="_run_typescript_check",
                msg="tsc not found on server, skipping TypeScript check"
            )
            return True, ""

        except subprocess.TimeoutExpired:
            self.logger.info(
                func_name="_run_typescript_check",
                msg="tsc timed out after 60s, skipping"
            )
            return True, ""

        except Exception as e:
            print("RUN TYPESCRIPT CHECK ERROR", e)
            self.logger.error(
                func_name="_run_typescript_check",
                msg=f"Unexpected error during tsc check: {e}"
            )
            return True, ""  # Fail open — never block deploy on unexpected errors


_ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


# Matches long runs of spinner characters like \|/-\|/-\
_spinner_inline = re.compile(r"(?:[\\|/\-]{2,})")

# Matches lines that are *only* spinner junk (e.g. "|", "-", "/")
_spinner_lines = re.compile(r"^[\\|/\-]+\s*$", re.MULTILINE)

def strip_logs(text: str) -> str:
    """Clean docker logs from npm spinners and ANSI escapes."""
    # Normalize newlines
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Remove ANSI codes
    text = _ansi_escape.sub("", text)
    # Remove inline spinner junk
    text = _spinner_inline.sub("", text)
    # Remove spinner-only lines
    text = _spinner_lines.sub("", text)
    # Cleanup excessive blank lines
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()
