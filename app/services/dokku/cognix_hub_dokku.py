import asyncio
import io
import os
import time
import tempfile
import re
import subprocess
from typing import Tuple, Optional
import paramiko
from app.config import settings
from app.util.logger import AppLogger


class CognixHubDokku:
    """
    Client for interacting with the Cognix Hub Dokku server.
    Handles SSH connections, command execution, and file syncing.
    """
    
    def __init__(self, app_name: str, project_id: str, logger: Optional[AppLogger] = None):
        """
        Initialize Dokku client for a specific app.
        
        Args:
            app_name: Dokku app name (e.g., "preview-cognix-57722390")
            project_id: Project ID for logging
            logger: Optional logger instance
        """
        self.app_name = app_name
        self.project_id = project_id
        self.host = settings.DOKKU_HOST
        self.user = settings.DEPLOY_USER
        self.ssh_key = settings.DOKKU_DEPLOY_SSH
        self.logger = logger or AppLogger("app/services/dokku/cognix-hub-dokku.py -- CognixHubDokku", project_id)
    
    def _create_dokku_ssh_client(self) -> paramiko.SSHClient:
        """
        Create and return an SSH client connected as the 'dokku' user.
        Used for dokku commands like git:from-image, apps:create, etc.
        Separate from the deploy user client used for file operations.
        
        Returns:
            Configured paramiko.SSHClient instance connected as dokku user
        """
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        normalized_key = (
            settings.DOKKU_USER_SSH  # ← separate key for dokku user
            .replace("\\n", "\n")
            .replace("\r\n", "\n")
            .strip()
        )

        with tempfile.NamedTemporaryFile(mode='wb', delete=False, suffix='.pem') as key_file:
            key_file.write((normalized_key + "\n").encode('utf-8'))
            key_file.flush()
            temp_key_path = key_file.name

        try:
            os.chmod(temp_key_path, 0o600)

            ssh.connect(
                hostname=self.host,
                username="dokku",  # ← dokku user, not deploy user
                key_filename=temp_key_path,
                timeout=30,
                look_for_keys=False,
                allow_agent=False,
            )

            return ssh

        finally:
            try:
                os.unlink(temp_key_path)
            except Exception:
                pass

    def _create_ssh_client(self) -> paramiko.SSHClient:
        """
        Create and return an authenticated SSH client as deploy user.
        
        Returns:
            Configured paramiko.SSHClient instance
        """
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        # Create temporary key file from env variable
        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.pem') as key_file:
            key_file.write(settings.DOKKU_DEPLOY_SSH)
            key_file.flush()
            temp_key_path = key_file.name
        
        try:
            # Set proper permissions
            os.chmod(temp_key_path, 0o600)
            
            # Connect using key file (paramiko auto-detects key type)
            ssh.connect(
                hostname=self.host,
                username=self.user,
                key_filename=temp_key_path,
                timeout=30,
                look_for_keys=False,
                allow_agent=False
            )
            
            return ssh
            
        finally:
            # Clean up temp key file
            try:
                os.unlink(temp_key_path)
            except:
                pass
    
    
    def execute_command(
        self,
        command: str,
        timeout: int = 120,
        in_container: bool = False,
        use_run: bool = False,
        use_dokku_user: bool = False,  # ← switches between deploy user and dokku user
    ) -> Tuple[bool, str]:
        """
        Execute a command on the Dokku server.
        
        Args:
            command: Command to execute
            timeout: Command timeout in seconds
            in_container: If True, runs command inside the app container (deploy user only)
            use_run: If True, uses 'dokku run' instead of 'dokku enter'
            use_dokku_user: If True, connects as 'dokku' user for dokku CLI commands.
                            If False, connects as deploy user for file ops / container commands.
        
        Returns:
            Tuple of (success: bool, output: str)
        """
        try:
            # Pick the right SSH client based on which user we need
            ssh = self._create_dokku_ssh_client() if use_dokku_user else self._create_ssh_client()

            # Build the full command
            if use_dokku_user:
                # dokku user SSH — command is already a raw dokku command e.g. "git:from-image app tag"
                full_command = command
            elif in_container:
                if use_run:
                    full_command = f"dokku run {self.app_name} /bin/sh -c {repr(command)}"
                else:
                    full_command = f"dokku enter {self.app_name} web /bin/sh -c {repr(command)}"
            else:
                full_command = command

            self.logger.info(func_name="execute_command", msg=f"Executing: {full_command}")

            stdin, stdout, stderr = ssh.exec_command(full_command, timeout=timeout)
            exit_status = stdout.channel.recv_exit_status()

            stdout_output = stdout.read().decode("utf-8")
            stderr_output = stderr.read().decode("utf-8")

            combined_output = stdout_output
            if stderr_output:
                combined_output += f"\n\nSTDERR:\n{stderr_output}"

            ssh.close()

            success = exit_status == 0
            self.logger.info(func_name="execute_command", msg=f"Exit status: {exit_status}, Success: {success}")

            return success, combined_output.strip()

        except paramiko.SSHException as e:
            error_msg = f"SSH connection failed: {str(e)}"
            self.logger.error(func_name="execute_command", msg=error_msg)
            return False, error_msg

        except Exception as e:
            error_msg = f"Command execution failed: {str(e)}"
            self.logger.error(func_name="execute_command", msg=error_msg)
            return False, error_msg

    def to_wsl(self, path: str):
        if not path:
            return path

        # only convert true Windows drive paths like C:\...
        if len(path) > 2 and path[1] == ":" and path[2] in ["\\", "/"]:
            drive = path[0].lower()
            rest = path[3:].replace("\\", "/")
            return f"/mnt/{drive}/{rest}"

        return path

    def sync_code(
        self,
        local_path: str,
        force_restart: bool = False,
        max_retries: int = 5,
        retry_delay: float = 5.0
    ) -> Tuple[bool, str]:
        """
        Sync local repository code to Dokku storage using rsync.
        Files appear instantly in the running container via the mount.

        Retries with exponential backoff if rsync fails (e.g. dokku app
        setup hasn't finished yet on first project creation).

        Args:
            local_path: Local directory path to sync
            force_restart: Whether to force container restart after sync
            max_retries: Maximum number of retry attempts on failure
            retry_delay: Initial delay between retries in seconds (doubles each attempt)

        Returns:
            Tuple of (success: bool, message: str)
        """
        try:
            storage_path = f"/var/lib/dokku/data/storage/{self.app_name}-code"

            self.logger.info(
                func_name="sync_code",
                msg=f"Syncing from {local_path} to {storage_path}"
            )

            normalized_key = (
                self.ssh_key
                .replace("\\n", "\n")   # convert escaped newlines
                .replace("\r\n", "\n")  # normalize windows line endings
                .strip()
            )

            # Create temporary key file from env variable
            # Use binary mode to prevent Windows from converting \n to \r\n
            with tempfile.NamedTemporaryFile(mode='wb', delete=False, suffix='.pem') as key_file:
                key_file.write((normalized_key + "\n").encode('utf-8'))
                key_file.flush()
                temp_key_path = key_file.name

            # Set proper permissions on temp key file
            os.chmod(temp_key_path, 0o600)

            # -----------------------------
            # Convert paths if WSL
            # -----------------------------
            if settings.ENV == "development":
                source_path = self.to_wsl(local_path)
                # Create WSL-native temp key path
                ssh_key_path = f"/tmp/{os.path.basename(temp_key_path)}"

                # Copy key into WSL filesystem
                subprocess.run([
                    "wsl",
                    "cp",
                    self.to_wsl(temp_key_path),
                    ssh_key_path
                ], check=True)

                 # Fix permissions INSIDE WSL
                subprocess.run([
                    "wsl",
                    "chmod",
                    "600",
                    ssh_key_path
                ], check=True)
                print("SOURCE  PATH", source_path, "WSL KEY PATH", ssh_key_path)

                self.logger.info(func_name="sync_code", msg="Using WSL rsync paths")
            else:
                source_path = local_path
                ssh_key_path = temp_key_path
            # Build rsync command
            rsync_base = [
                "rsync",
                "-avz",
                "--delete",  # Remove files that were deleted locally
                "--rsync-path=sudo rsync",  # Run rsync as root on remote (deploy user needs sudo)
                "--exclude=node_modules",
                "--exclude=.next",
                "--exclude=.git",
                "--exclude=.env.local",
                "--exclude=package-lock.json",
                "-e",
                f"ssh -i {ssh_key_path} -o StrictHostKeyChecking=no",
                f"{source_path}/",
                f"{self.user}@{self.host}:{storage_path}/"
            ]

            # Environment-aware execution
            if settings.ENV == "development":
                rsync_cmd = ["wsl"] + rsync_base
            else:
                rsync_cmd = rsync_base

            # Execute rsync with retry logic
            last_error = ""
            delay = retry_delay
            for attempt in range(max_retries + 1):
                result = subprocess.run(
                    rsync_cmd,
                    capture_output=True,
                    text=True,
                    timeout=60
                )

                if result.returncode == 0:
                    if attempt > 0:
                        self.logger.info(
                            func_name="sync_code",
                            msg=f"✓ Code synced successfully after {attempt + 1} attempts"
                        )
                    else:
                        self.logger.info(func_name="sync_code", msg="✓ Code synced successfully")
                    break

                last_error = result.stderr
                if attempt < max_retries:
                    self.logger.info(
                        func_name="sync_code",
                        msg=f"Rsync attempt {attempt + 1}/{max_retries + 1} failed, "
                            f"retrying in {delay:.0f}s: {last_error.strip()}"
                    )
                    time.sleep(delay)
                    delay = min(delay * 2, 30)  # cap at 30s
            else:
                # All retries exhausted
                return False, f"Rsync failed after {max_retries + 1} attempts: {last_error}"

            # Optional restart
            if force_restart:
                restart_success, restart_msg = self.restart()
                if restart_success:
                    return True, f"Code synced and restarted: {restart_msg}"
                else:
                    return True, f"Code synced but restart failed: {restart_msg}"

            return True, "Code synced - Next.js will hot-reload automatically"

        except Exception as e:
            error_msg = f"Sync failed: {str(e)}"
            self.logger.error(func_name="sync_code", msg=error_msg)
            return False, error_msg

        finally:
            # Clean up temp key file
            if 'temp_key_path' in locals() and os.path.exists(temp_key_path):
                try:
                    os.unlink(temp_key_path)
                except:
                    pass
    
    def restart(self) -> Tuple[bool, str]:
        """
        Restart the Dokku app.
        
        Returns:
            Tuple of (success: bool, output: str)
        """
        return self.execute_command(
            command=f"ps:restart {self.app_name}",  # ← also drop the "dokku" prefix, dokku user doesn't need it
            use_dokku_user=True,
        )
    
    def get_logs(self, lines: int = 100, follow: bool = False) -> Tuple[bool, str]:
        """
        Get application logs.
        
        Args:
            lines: Number of log lines to retrieve
            follow: If True, follows logs (not recommended for programmatic use)
        
        Returns:
            Tuple of (success: bool, logs: str)
        """
        command = f"logs {self.app_name} --num {lines}"  # ← drop "dokku" prefix
        if follow:
            command += " --tail"
        return self.execute_command(command, use_dokku_user=True, timeout=30)
    
    def get_config(self, key: Optional[str] = None) -> Tuple[bool, str]:
        """
        Get environment configuration.
        
        Args:
            key: Specific config key to retrieve. If None, returns all config.
        
        Returns:
            Tuple of (success: bool, config: str)
        """
        command = f"config {self.app_name}"
        if key:
            command += f" | grep {key}"
        return self.execute_command(command, use_dokku_user=True)
    
    def get_log_snapshot(self) -> set[str]:
        """Capture existing log lines before a sync so we can ignore them later."""
        success, logs = self.get_logs(lines=60)
        if not success:
            return set()
        return set(self.strip_ansi_codes(logs).split("\n"))

    def set_config(self, config_vars: dict[str, str]) -> Tuple[bool, str]:
        """
        Set environment variables.
        
        Args:
            config_vars: Dictionary of key-value pairs to set
        
        Returns:
            Tuple of (success: bool, output: str)
        
        Example:
            >>> dokku.set_config({"DATABASE_URL": "postgres://...", "NODE_ENV": "production"})
        """
        # Build config string: KEY1=value1 KEY2=value2
        config_str = " ".join([f"{k}='{v}'" for k, v in config_vars.items()])
        return self.execute_command(
            command=f"config:set {self.app_name} {config_str}",
            use_dokku_user=True,
        )
    
    def run_npm_command(self, npm_command: str, timeout: int = 300) -> Tuple[bool, str]:
        """
        Run an npm command in the container.
        
        Args:
            npm_command: npm command to run (e.g., "install", "run build")
            timeout: Command timeout in seconds
        
        Returns:
            Tuple of (success: bool, output: str)
        
        Example:
            >>> dokku.run_npm_command("install --save lodash")
            >>> dokku.run_npm_command("run build")
        """
        return self.execute_command(
            command=f"npm {npm_command}",
            timeout=timeout,
            in_container=True
        )
    
    async def wait_for_env_ready(self, required_keys: list[str], timeout: int = 120) -> bool:
        """Poll dokku config until required env vars are present"""
        interval = 5
        attempts = timeout // interval

        self.logger.info(
            func_name="wait_for_env_ready",
            msg=f"Waiting for env vars to be set: {required_keys} (timeout: {timeout}s, polling every {interval}s)"
        )

        for attempt in range(attempts):
            self.logger.info(
                func_name="wait_for_env_ready",
                msg=f"Attempt {attempt + 1}/{attempts} - fetching dokku config..."
            )

            success, output = self.get_config()

            if not success:
                self.logger.error(
                    func_name="wait_for_env_ready",
                    msg=f"Failed to retrieve dokku config: {output}"
                )
            else:
                missing_keys = [key for key in required_keys if key not in output]
                found_keys = [key for key in required_keys if key in output]

                self.logger.info(
                    func_name="wait_for_env_ready",
                    msg=f"Config retrieved ✓ | Found: {found_keys} | Missing: {missing_keys}"
                )

                if not missing_keys:
                    self.logger.info(
                        func_name="wait_for_env_ready",
                        msg=f"✅ All required env vars confirmed set after {attempt + 1} attempt(s)"
                    )
                    return True

            await asyncio.sleep(interval)

        self.logger.error(
            func_name="wait_for_env_ready",
            msg=f"❌ Timed out after {timeout}s waiting for env vars: {required_keys}"
        )
        return False

    def get_storage_path(self) -> str:
        """
        Get the storage path for this app on the Dokku server.

        Returns:
            Full storage path string
        """
        return f"/var/lib/dokku/data/storage/{self.app_name}-code"

    # Next.js error patterns that indicate compilation/runtime failures
    NEXTJS_ERROR_PATTERNS = [
        "Failed to compile",
        "Module not found",
        "Type error:",
        "SyntaxError:",
        "Unhandled Runtime Error",
        "Module build failed",
        "Error:  Cannot find module",
        "ReferenceError:",
        "TypeError:",
        "Collecting page data for",  # Next.js build error preamble
        "Build error occurred",
    ]

    NEXTJS_READY_PATTERNS = [
        "✓ Ready in",                          # full restart (what you see in logs)
        "✓ Compiled middleware",               # middleware recompile
        "compiled client and server successfully",
        "compiled successfully",
        "ready - started server",              # older Next.js versions
    ]
    
    def check_health_after_sync(self, wait_seconds: int = 5) -> Tuple[bool, Optional[str]]:
        """
        Wait for Next.js hot-reload to process, then check container logs
        for compilation or runtime errors.

        Args:
            wait_seconds: Seconds to wait for hot-reload before checking logs

        Returns:
            Tuple of (healthy: bool, error_text: str or None)
        """
        self.logger.info(
            func_name="check_health_after_sync",
            msg=f"Waiting {wait_seconds}s for hot-reload before checking logs"
        )
        time.sleep(wait_seconds)

        success, logs = self.get_logs(lines=50)
        if not success:
            self.logger.error(
                func_name="check_health_after_sync",
                msg=f"Could not retrieve logs: {logs}"
            )
            return True, None  # Can't determine health, assume OK

        # Strip ANSI codes from logs before processing
        clean_logs = self.strip_ansi_codes(logs)
        print("=====================")
        self.logger.info(func_name="check_health_after_sync", msg=f"Cleaned Logs -- {clean_logs}")
        print("=====================")
        error_lines = []
        capture_remaining = False

        for line in clean_logs.split('\n'):
            # If we already found an error header, capture subsequent context lines
            if capture_remaining:
                stripped = line.strip()
                # Stop capturing at blank lines or new log timestamps
                if not stripped or (len(stripped) > 20 and stripped[0:4].isdigit()):
                    capture_remaining = False
                else:
                    error_lines.append(stripped)
                continue

            for pattern in self.NEXTJS_ERROR_PATTERNS:
                if pattern in line:
                    error_lines.append(line.strip())
                    capture_remaining = True
                    break

        if error_lines:
            error_text = "\n".join(error_lines)
            self.logger.error(
                func_name="check_health_after_sync",
                msg=f"Detected errors after sync:\n{error_text}"
            )
            return False, error_text

        self.logger.info(
            func_name="check_health_after_sync",
            msg="No errors detected after sync"
        )
        return True, None
    
    def wait_for_nextjs_ready(
        self,
        baseline: set[str],
        timeout: int = 60,
        poll_interval: float = 2.0,
    ) -> Tuple[bool, Optional[str]]:
        """
        After a sync, poll logs and only look at lines newer than the baseline.
        Returns (healthy, error_text_or_None)
        """
        deadline = time.time() + timeout

        while time.time() < deadline:
            success, logs = self.get_logs(lines=60)
            if not success:
                time.sleep(poll_interval)
                continue

            new_lines = [
                line for line in self.strip_ansi_codes(logs).split("\n")
                if line.strip() and line not in baseline
            ]

            for line in new_lines:
                # Ready signal — fire deploy_complete
                if any(p in line for p in self.NEXTJS_READY_PATTERNS):
                    self.logger.info(func_name="wait_for_nextjs_ready", msg=f"✅ Ready: {line.strip()}")
                    return True, None

                # Error signal — fire deploy_error
                if any(p in line for p in self.NEXTJS_ERROR_PATTERNS):
                    self.logger.error(func_name="wait_for_nextjs_ready", msg=f"❌ Error: {line.strip()}")
                    return False, line.strip()

            time.sleep(poll_interval)

        # Timed out without seeing either — assume OK
        self.logger.info(func_name="wait_for_nextjs_ready", msg="Timed out waiting for ready signal")
        return True, None

    async def ensure_production_app_exists(self, env_vars: dict[str, str], app_name: str) -> Tuple[bool, str]:
        """
        Idempotent production app setup.
        Uses DB state to track which phases have already run.
        
        Phases:
        'none'      → app not created yet
        'created'   → app + domain created, awaiting first deploy
        'ready'     → first deploy done, ports + SSL configured

        """
        from app.database.operations import DatabaseOperations
        
        db = DatabaseOperations()
        status = await db.get_prod_dokku_status(self.project_id)  # returns 'none' | 'created' | 'ready'

        # ── Phase 1: Create app + domain (only if never created) ────────────────
        if status == "none":
            try:
                self.execute_command(f"apps:create {app_name}", ignore=["already exists"])
                
                domain = f"{app_name}.dokku-ocean.cognix.live"
                self.execute_command(f"domains:add {app_name} {domain}", ignore=["already exists"])
                
                # Set env vars
                env_string = " ".join([f"{k}='{v}'" for k, v in env_vars.items()])
                self.execute_command(f"config:set --no-restart {app_name} NODE_ENV='production' {env_string}")

                await db.set_prod_dokku_status(self.project_id, "created")
                status = "created"
                
            except Exception as e:
                return False, f"Failed to create production app: {e}"

        # ── Phase 2: Update env vars on subsequent deploys ───────────────────────
        # Always update env vars in case they changed (new Supabase keys etc)
        if status in ("created", "ready"):
            try:
                env_string = " ".join([f"{k}='{v}'" for k, v in env_vars.items()])
                self.execute_command(f"config:set --no-restart {app_name} {env_string}")
            except Exception as e:
                # Non-fatal — log and continue
                self.logger.error(func_name="ensure_production_app_exists", msg=f"Failed to update env vars: {e}")

        return True, status  # caller gets status so deploy_to_production knows what to do after

    @staticmethod
    def strip_ansi_codes(text: str) -> str:
        """
        Remove ANSI color codes and escape sequences from text.
        
        Args:
            text: Text potentially containing ANSI codes
            
        Returns:
            Clean text without ANSI codes
        """
        # Pattern matches all ANSI escape sequences
        ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
        return ansi_escape.sub('', text)

    # Class-level constant alongside your other patterns
    DOKKU_NOOP_PATTERNS = [
        "No changes detected",
        "already exists",
        "No healthchecks found",
        "No web listeners specified",
    ]

    def _is_noop(self, output: str) -> bool:
        """Return True if the output indicates a no-op rather than a real failure."""
        return any(pattern in output for pattern in self.DOKKU_NOOP_PATTERNS)
        
    def deploy_image(self, image_tag: str) -> Tuple[bool, str]:
        """
        Tell Dokku to pull and deploy a Docker image from DockerHub. Force pull everytime to overwrite
        
        Args:
            image_tag: Full image tag e.g. "cognixworker/cognix-abc123:production"
        
        Returns:
            Tuple of (success: bool, output: str)
        """
        self.logger.info(
            func_name="deploy_image",
            msg=f"→ Deploying image {image_tag} to app {self.app_name}"
        )

        success, output = self.execute_command(
            command=f"git:from-image {self.app_name} {image_tag}",
            in_container=False,
            timeout=300,  # image pull + deploy can take a while
            use_dokku_user=True
        )

        print("GIT FROM IMAGE RESULT", success, output)

        
        # if not success and self._is_noop(output):
        #     self.logger.info(func_name="deploy_image", msg=f"✅ No-op deploy — app already up to date")
        #     return True, output
       
        if not success:
            self.logger.error(
                func_name="deploy_image",
                msg=f"❌ Deploy failed: {output}"
            )
            return False, output

        
        # 🧹 Remove pulled source image from Dokku server
        cleanup_success, cleanup_output = self.execute_command(
            command=f"docker image rm {image_tag} || true",
        )


        if not cleanup_success:
            self.logger.error(
                func_name="deploy_image",
                msg=f"⚠️ Cleanup failed (non-fatal): {cleanup_output}"
            )


        self.logger.info(
            func_name="deploy_image",
            msg=f"✅ Successfully deployed {image_tag} to {self.app_name}"
        )
        return True, output

    def https_encrypt_app(self, app_name: str) -> Tuple[bool, str]:
        """
        Set up ports and trigger Let's Encrypt SSL for a Dokku app.
        
        Returns:
            Tuple of (success: bool, output: str)
        """
        self.logger.info(func_name="https_encrypt_app", msg=f"→ Setting up HTTPS for: {app_name}")
        
        try:
            steps = [
                (f"ports:set {app_name} http:80:3000", 120),
                (f"letsencrypt:set {app_name} email cognixworker@gmail.com", 120),
                (f"letsencrypt:enable {app_name}", 300),  # longer timeout — cert provisioning
            ]

            for command, timeout in steps:
                success, output = self.execute_command(
                    command=command,
                    use_dokku_user=True,
                    timeout=timeout,
                )
                if not success:
                    self.logger.error(func_name="https_encrypt_app", msg=f"❌ Failed at '{command}': {output}")
                    return False, f"Failed at '{command}':\n{output}"

            self.logger.info(func_name="https_encrypt_app", msg=f"✅ HTTPS enabled for {app_name}")
            return True, "HTTPS enabled successfully"

        except Exception as e:
            self.logger.error(func_name="https_encrypt_app", msg=f"Exception: {e}")
            return False, f"Encryption failed: {e}"