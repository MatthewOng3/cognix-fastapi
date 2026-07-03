from __future__ import annotations

from typing import Literal

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.database.operations import DatabaseOperations
from app.services.integrations.integration_types import IntegrationService
from app.util.logger import AppLogger


class IntegrationRequiredError(Exception):
    def __init__(self, service_name: str, data: dict):
        super().__init__(f"Integration required for {service_name}")
        self.data = data

class IntegrationRequest(BaseModel):
    """Request for integration setup"""

    integration_type: str
    service_name: str
    required_credentials: list[str]
    setup_instructions: str
    callback_url: str | None = None

class IntegrationResponse(BaseModel):
    """Response from integration setup"""

    integration_id: str
    status: Literal["pending", "completed", "failed"]
    credentials: dict[str, str] | None = None
    error_message: str | None = None

logger = AppLogger("app/agent/developer/tools/integration_llm_tools.py")

@tool()
def check_integration(
    service_name: IntegrationService,
    config: RunnableConfig,
) -> dict:
    """:Description:
    Checks if a required backend integration (e.g. Supabase) has been set up for the project.

    ONLY call this when the request explicitly requires:
    - User authentication or login/signup
    - Database read/write operations
    - User-specific or persisted data

    DO NOT call this for:
    - Static or presentational pages (landing, marketing, pricing, about, contact)
    - Pages with no runtime data requirements
    - Any request where seo_required: true and no backend contract exists

    Args:
    ----
        service_name -> Enum of integrations we allow, currently just supabase
        config -> Tool Runtime Args set in agent init. 

    Returns dict:
        "integration_service" -> service_name
        "integration_exists"-> boolean value and true if an integration is found that matches service name
        "message": -> Free form text

    """
    try:
        runtime_args: ToolRuntimeArgs = config["configurable"]
        project_id = runtime_args["project_id"]
        thread_id = runtime_args["thread_id"]

        # Normalize service name to plain string (handles Enum)
        service_name_str = service_name.value if hasattr(service_name, "value") else str(service_name)

        # Checks database to see if a pending integration has been made for a project
        project_integration = DatabaseOperations.get_project_integration(project_id=project_id, service_name=service_name_str) or []
        print("PROJECT INTEGRATION RETURNED", project_integration)
        # Check if service name exists in project integrations list (rows are dicts)
        # exists = any(
        #     (pi.get("integration_name", "").strip().lower() == service_name_str.strip().lower() and pi.get("is_active") == True)
        #     for pi in project_integrations
        # )
        exists = False
        if project_integration:
            # Row exists, check if it's active
            exists = project_integration.get("is_active", False) is True

        # logger.info(
        #     func_name="check_integration",
        #     msg=f"Existing integration retrieved: {project_integration}, exists={exists}"
        # )

        # If integration doesn't exist or isn't active, create a pending one
        if not exists:
            if not project_integration   :
                # No row exists → create new integration
                result = DatabaseOperations.create_integration(
                    project_id=project_id,
                    service_name=service_name_str,
                    repo_id=runtime_args["repo_id"],
                    thread_id=thread_id,
                )
                if result:
                    logger.info(func_name="check_integration",  msg="New integration created")

            return {
                "integration_service": service_name_str,
                "integration_exists": exists,
                "message": f"Integration not found or inactive. Pending integration for {service_name_str} requested",
            }


        return {
            "integration_service": service_name_str,
            "integration_exists": exists,
            "message": f"Integration status checked, integration for {service_name_str} found",
        }

    # except IntegrationRequiredError:
    #     # Re-raise so the agent loop can catch it
    #     raise
    except Exception as e:
        logger.error(func_name="check_integration", msg=f"Error with check integration tool {e}")
        try:
            service_name_str = service_name.value if hasattr(service_name, "value") else str(service_name)
        except Exception:
            service_name_str = str(service_name)
        return {
            "integration_service": service_name_str,
            "integration_exists": False,
            "message": f"Failed to check integration status: {e!s}",
        }
