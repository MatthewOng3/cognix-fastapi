import os
import shutil
import subprocess
from typing import Any


def build_in_docker(repo_path: str) -> tuple[bool, str]:
    """Runs `npm install` and `npm run build` inside Docker and returns success + logs.
    Logs are streamed in real-time to stdout for debugging.
    """
    docker_mount_path = repo_path.replace(os.sep, "/")
    log_lines = []

    docker_cmd = [
        "docker", "run", "--rm",
        "-v", f"{docker_mount_path}:/app",
        "-v", "agent-node-modules:/app/node_modules",
        "-w", "/app",
        "node:18",
        "sh", "-c",
        "npm install && npm run build",
    ]

    try:
        print("🛠️ Starting Docker build for:", repo_path)
        print("📦 Running:", " ".join(docker_cmd))

        process = subprocess.Popen(
            docker_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        # Live logging
        for line in process.stdout:
            print("🌀", line.strip())
            log_lines.append(line)

        process.wait(timeout=300)

        success = process.returncode == 0
        return success, "".join(log_lines)

    except subprocess.TimeoutExpired:
        process.kill()
        return False, "[⏰ ERROR] Docker build timed out (after 5 minutes)"
    except Exception as e:
        return False, f"[🚨 ERROR] {e!s}"

# TODO, Use the install_package tool. Prebuild docker image to ECR maybe
# TODO Then build off the docker image and save that also to ECR?
# TODO Then use Dokku to deploy after success.
def verify_repo_build(tool_args: dict[str, Any]) -> (bool, str):
    repo_manager = tool_args["repo_manager"]
    temp_repo_url = repo_manager.clone_repo_to_temp_dir()

    try:
        success, logs = build_in_docker(temp_repo_url)
        return success, logs
    except Exception as e:
        return False,  f"Unexpected error: {e!s}"
    finally:
        shutil.rmtree(temp_repo_url)
