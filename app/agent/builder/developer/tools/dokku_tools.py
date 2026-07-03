# app/agent/developer/tools/dokku_tools.py

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.services.dokku.cognix_hub_dokku import CognixHubDokku

ALLOWED_DOKKU_COMMANDS = [
    "ps:report",
    "ps:restart", 
    "logs",
    "config:show",
    "checks:report",
]

@tool
def run_dokku_command(command: str, config: RunnableConfig) -> dict:
    """
    Run a safe, read-mostly Dokku command on the user's hosted app.
    Use this to diagnose issues, check app status, or retrieve logs.
    
    Allowed commands:
    - ps:report: Check app process status
    - ps:restart: Restart the app
    - logs: Retrieve recent app logs
    - config:show: Show environment variables
    - checks:report: Check zero-downtime status
    
    Args:
        command: The dokku subcommand to run (e.g., "ps:report", "logs --num 50")
    """
    dokku: CognixHubDokku = config["configurable"]["dokku_client"]
    app_name = dokku.app_name

    # Safety: only allow known safe commands
    base_command = command.split()[0]
    if base_command not in ALLOWED_DOKKU_COMMANDS:
        return {
            "success": False,
            "output": f"Command '{base_command}' is not permitted. Allowed: {ALLOWED_DOKKU_COMMANDS}"
        }

    full_command = f"dokku {command} {app_name}"
    success, output = dokku.execute_command(full_command, in_container=False)
    
    return {"success": success, "output": output}