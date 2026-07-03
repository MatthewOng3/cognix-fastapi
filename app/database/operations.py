from datetime import datetime
from pickle import TRUE
from re import L
from typing import Any, List, Optional, TypedDict, Union, TYPE_CHECKING
from decimal import Decimal
from datetime import datetime, timezone

if TYPE_CHECKING:
    from app.agent.builder.supervisor.task_types import BackendContract, TaskContext
from app.database.schemas import (
    CreditTransactionsSchema,
    MessageRole,
    ModelUsageLogs,
    ProjectIntegrationSchema,
    ProjectSchema,
    UserProductionDeployment,
    UserProductionDeploymentHistory,
    UserSchema,
)
 
from app.services.pinecone.types import FileMetadata
from app.supabase.server import supabase
from app.util.logger import AppLogger


logger = AppLogger("app/database/operations")

class Secret(TypedDict):
    secret_name: str
    secret_value: str

 
class CreditTransaction(TypedDict):
    user_id: str
    amount: float
    balance_after: float
    transaction_type: str
    description: Optional[str]
    metadata: Optional[dict[str, Any]]
    

class DatabaseOperations:
    """Database operations for Supabase"""

    @staticmethod
    async def insert_chat_message(
        chat_session_id: str,
        role: MessageRole,
        content: str | None = None,
        components: List[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Insert a chat message into the database"""
        try:
            data = {
                "chat_session_id": chat_session_id,
                "content": content,
                "role": role.value,
            }

            # Include content_component only if provided
            if components is not None:
                # Expecting a dict with shape {"component_type": str, "component_props": dict[str, Any]}
                data["components"] = components

            response = (supabase.table("chat_history").insert(data).execute())
 
           
            return response.data[0] if response.data else {}

        except Exception as e:
            print(f"Error inserting chat message: {e}")
            raise
    
    @staticmethod
    def insert_credit_transaction(
        credit_transaction:CreditTransaction
    ) -> dict[str, Any]:
        """Insert credit transaction"""
        try:
            def _json_safe(value: Any) -> Any:
                if isinstance(value, Decimal):
                    return float(value)
                if isinstance(value, dict):
                    return {k: _json_safe(v) for k, v in value.items()}
                if isinstance(value, list):
                    return [_json_safe(v) for v in value]
                if isinstance(value, tuple):
                    return [_json_safe(v) for v in value]
                return value

            safe_transaction = _json_safe(credit_transaction)
            response = (supabase.table("credit_transaction").insert(safe_transaction).execute())
            
            # logger.info(func_name="insert_credit_transaction", msg=f"✅ Credit Transaction inserted: {response.data}")
            return response.data[0] if response.data else {}

        except Exception as e:
            print(f"Error inserting credit transaction: {e}")
            raise
    
    @staticmethod
    def insert_model_usage_log(
        model_log: ModelUsageLogs
    ) -> dict[str, Any]:
        """Insert a chat message into the database"""
        try:
            # 
            model_log_dict = model_log.model_dump()

            response = (supabase.table("model_usage_log").insert(model_log_dict).execute())
 
           
            return response.data[0] if response.data else {}

        except Exception as e:
            print(f"Error inserting credit transaction: {e}")
            raise

    @staticmethod
    def get_user(
        user_id: str
    ) -> Optional[UserSchema]:
        try:
            response = (
                supabase.table("user")
                .select('*')
                .eq("user_id", user_id).single().execute()
            )
            print("RETURNED GET USER", response)
            data = getattr(response, "data", None)
            if not data:
                return None
            # Keep return type consistent: dict-like row, not list.
            return data
        
        except Exception as e:
            print(f"Error getting user: {e}")
            return None

    @staticmethod
    def get_thread_credit_usage(
        user_id: str,
        project_id: str,
        thread_id: str
    ) -> float:
        try:
            response = supabase.rpc(
                "model_thread_cost",
                {"p_user_id": user_id, "p_project_id": project_id, "p_thread_id": thread_id}
            ).execute()

            if response.data is not None:
                return float(response.data)
            return 0.0
        
        except Exception as e:
            logger.error(
                func_name="get_thread_credit_usage",
                msg=(
                    f"Failed to get thread credit usage for user_id={user_id}, "
                    f"project_id={project_id}, thread_id={thread_id}: {e}"
                ),
            )
            return 0.0

    @staticmethod
    def update_user(user_id: str, updates: dict[str, Any]) -> Optional[UserSchema]:
        """
        Update one or more columns in the user table for a given user_id.

        Example:
            update_user("abc123", {"credit_balance": 12.5, "is_premium": True})
        """
        try:
            # ✅ Validate that all provided fields exist in the schema
            invalid_fields = [key for key in updates.keys() if key not in UserSchema.model_fields]
            if invalid_fields:
                raise ValueError(f"Invalid column(s): {', '.join(invalid_fields)}")

            normalized_updates = {}
            for key, value in updates.items():
                if hasattr(value, "__float__") and not isinstance(value, bool):
                    try:
                        normalized_updates[key] = float(value)
                        continue
                    except (TypeError, ValueError):
                        pass
                normalized_updates[key] = value

            
            # ✅ Perform update
            #
            # NOTE: supabase-py query-builder chaining differs across versions.
            # Some versions return a filter builder that doesn't support `.select()`.
            # Rely on the default "returning representation" behavior instead.
            response = (
                supabase.table("user")
                .update(normalized_updates)
                .eq("user_id", user_id)
                .execute()
            )

            data = getattr(response, "data", None)
            row: dict[str, Any] | None
            if isinstance(data, list):
                row = data[0] if data else None
            elif isinstance(data, dict):
                row = data
            else:
                row = None

            if not row:
                print(f"No user found with id {user_id}")
                return None

            # ✅ Return updated user as typed model
            return UserSchema(**row)

        except Exception as e:
            print(f"Error updating user: {e}")
            return None

    @staticmethod
    def get_chat_history(
        session_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Get chat history for a session"""
        try:
            response = (
                supabase.table("chat_history")
                .select("*")
                .eq("chat_session_id", session_id)
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            )
            
            return response.data or []
        
        except Exception as e:
            print(f"Error getting chat history: {e}")
            return []

    @staticmethod
    def get_project(
        project_id: str,
    ) -> ProjectSchema:
        """Get full project details"""
        try:
            response = (
                supabase.table("project")
                .select("*")
                .eq("project_id", project_id)
                .single()
                .execute()
            )

            if response.data:
                # Convert dict to Pydantic model
                return ProjectSchema(**response.data)
            return None

        except Exception as e:
            print(f"Error getting project: {e}")
            return None

    @staticmethod
    async def get_project_v2(
        project_id: str,
        columns: Optional[list[str]] = None,
    ) -> dict[str, Any] | None:
        """Get project details with optional column selection"""
        try:
            # if columns is None, select all, otherwise join the column names
            select_clause = "*" if columns is None else ",".join(columns)

            response = (
                supabase.table("project")
                .select(select_clause)
                .eq("project_id", project_id)
                .single()
                .execute()
            )

            return response.data
        except Exception as e:
            print(f"Error getting project: {e}")
            return None

    @staticmethod
    async def create_user_session(
        user_id: str,
        session_id: str,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a new chat session"""
        try:
            data = {
                "id": session_id,
                "user_id": user_id,
                "project_id": project_id,
                "created_at": datetime.utcnow().isoformat(),
                "last_activity": datetime.utcnow().isoformat(),
            }

            response = supabase.table("chat_sessions").insert(data).execute()
            return response.data[0] if response.data else {}

        except Exception as e:
            print(f"Error creating session: {e}")
            raise

    @staticmethod
    async def update_session_activity(session_id: str) -> bool:
        """Update session last activity timestamp"""
        try:
            response = (
                supabase.table("chat_sessions")
                .update({"last_activity": datetime.utcnow().isoformat()})
                .eq("id", session_id)
                .execute()
            )
            return bool(response.data)

        except Exception as e:
            print(f"Error updating session activity: {e}")
            return False

    @staticmethod
    def get_product_doc(project_id: str) -> str | None:
        """Get product doc"""
        try:
            response = (
                supabase.table("product_doc")
                .select("document_markdown")
                .eq("project_id", project_id)
                .single()
                .execute()
            )
            return response.data["document_markdown"]
        except Exception as e:
            print(f"Error getting product doc: {e}")
            return None

    @staticmethod
    async def update_product_doc(project_id: str, document: str) -> bool:
        """Upsert product document in markdown format"""
        try:

            response = (
                supabase.table("project")
                .update({
                    "document_markdown": document,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                })
                .eq("project_id", project_id)
                .execute()
            )

            if(bool(response.data)):
                completed = (
                    supabase.table("project")
                    .update({"generated_prd": True})
                    .eq("project_id", project_id)
                    .execute()
                )

            return bool(response.data)

        except Exception as e:
            print(f"Error updating session activity: {e}")
            return False
    
    @staticmethod
    def get_architecture_doc(project_id: str) -> str | None:
        """
        Get the architecture_doc markdown for a project, if present.
        """
        try:
            response = (
                supabase.table("project")
                .select("architecture_doc")
                .eq("project_id", project_id)
                .single()
                .execute()
            )

            if not response.data:
                return None

            return response.data.get("architecture_doc")
        except Exception as e:
            print(f"Error getting architecture doc: {e}")
            return None

    @staticmethod
    def update_architecture_doc(project_id: str, architecture_doc: str) -> bool:
        """
        Persist the architecture_doc markdown for a project.

        This is typically called once at the end of a build run after all
        coder agents have finished updating the in-memory document.
        """
        try:
            response = (
                supabase.table("project")
                .update(
                    {
                        "architecture_doc": architecture_doc,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                .eq("project_id", project_id)
                .execute()
            )

            return bool(response.data)
        except Exception as e:
            print(f"Error updating architecture doc: {e}")
            return False
    
    @staticmethod
    def get_pending_integration(
        project_id: str
    ) -> ProjectIntegrationSchema | None:
        """
        :Description:
            Currently grab the earliest pending integration to send to user. 
        """
        try:
            response = (
                supabase.table("project_integration")
                .select("*")
                .eq("project_id", project_id)
                .eq("status", "Pending")
                .order("created_at")
                .limit(1)
                .execute()
            )

            if not response.data:
                return None
                
            return response.data[0]  
            
        except Exception as e:
            print(f"Error retrieving pending integration: {e}")
            return None


    @staticmethod
    def get_project_integrations(
        project_id: str,
        columns: list[str] | str = "*",
    ) -> list[dict[str, ProjectIntegrationSchema]] | None:
        """
        Get list of integrations for a specific project.

        :param project_id: ID of the project.
        :param columns: Either "*" or a list of column names to select.
        """
        try:
            # If user passes a list, join it into a comma-separated string
            if isinstance(columns, list):
                select_str = ", ".join(columns)
            else:
                select_str = columns  # If already a string, keep as is

            response = (
                supabase.table("project_integration")
                .select(select_str)
                .eq("project_id", project_id)
                .execute()
            )

            return response.data

        except Exception as e:
            print(f"Error getting project integrations: {e}")
            return None

    @staticmethod
    def get_project_integration(
        project_id: str,
        service_name: str
    ) -> ProjectIntegrationSchema:
        """Get specific integration for a specific project"""
        try:
            response = (
                supabase.table("project_integration")
                .select("*")
                .eq("project_id", project_id)
                .eq("integration_name", service_name)
                .single()
                .execute()
            )
            return response.data or None
            
        except Exception as e:
            print(f"Error getting project integrations: {e}")
            return None

    @staticmethod
    def create_integration(
        project_id: str,
        service_name: str,
        repo_id: int,
        thread_id: str
    ) -> bool:
    
        try:
            # Fetch integration_id from integration table
            integration_response = (
                supabase.table("integration")
                .select("integration_id")
                .eq("service_name", service_name)
                .single()
                .execute()
            )
             
            if not integration_response.data:
                raise ValueError(f"No integration available for service_name={service_name}")

             
            integration_id = integration_response.data["integration_id"]

            # Insert into project_integration
            data = {
                "project_id": project_id,
                "integration_id": integration_id,
                "status": "Pending",
                "integration_name": service_name,
                "repo_id": repo_id,
                "thread_id": thread_id
            }
     
            response = (
                supabase.table("project_integration")
                .insert(data)
                .execute()
            )

      
            logger.info(func_name="create_integration", msg=f"✅ Integration Created {data}")
            # response.data is typically a list for inserts; return the first row if present
            return response.data[0] if response.data else False
        except Exception as e:
            logger.error(func_name="create_integration", msg=f"Error creating integration {e}")
            return False 

    
    @staticmethod
    def get_decrypted_secrets(project_id: str, decrypt: bool = True) -> Union[List[Secret], List[str]]:
        """
        :Description:
            Gets all secrets related to a user project, stored in Supabase Vault with identifier of {project_id}::{secret_name}.
            If `decrypt=True`, returns secrets with both names and values.
            If `decrypt=False`, returns only the secret names in List[str].
        """
         
        result = supabase.rpc("get_user_project_secrets", {
            "p_project_id": project_id
        }).execute()
        
        secrets = result.data or []
        
        if decrypt:
            # Return full decrypted secrets
            return secrets
        else:
            # Only return secret names
            return [s["secret_name"] for s in secrets]
    
    @staticmethod
    def insert_project_deployment(project_id: str, session_id: str, git_sha: str, status: str, is_successful: bool, branch:str = 'main') -> bool:
        """
        :Description:
            Insert a new project deployment log in the project_deployments table 
        """
        try:
            data = {
                "project_id": project_id,
                "session_id": session_id,
                "git_sha": git_sha,
                "branch": branch,
                "status": status,
                "is_successful": is_successful
            }
        
            logger.info(func_name="insert_project_deployment", msg=f"✅ Project Deployment Inserted: {data}")
            response = supabase.table("project_deployment").insert(data).execute()
            return True if response.data else False
        except Exception as e:
            print(f"Error creating project deployment log: {e}")
            return False

    @staticmethod
    def insert_project_build_run(
        project_id: str,
        thread_id: str,
        status: str,
        started_at: str,
        completed_at: str,
        duration_ms: int,
        error_message: str | None = None,
        total_cost: float | None = None,
    ) -> bool:
        """
        Persist a completed/cancelled/failed builder run for a project.
        """
        try:
            data = {
                "project_id": project_id,
                "thread_id": thread_id,
                "status": status,
                "started_at": started_at,
                "completed_at": completed_at,
                "duration_ms": duration_ms,
                "error_message": error_message,
                "total_cost": total_cost,
                "updated_at": completed_at,
            }

            response = supabase.table("project_build_run").insert(data).execute()
            return bool(response.data)
        except Exception as e:
            logger.error(func_name="insert_project_build_run", msg=f"Error inserting project build run: {e}")
            return False

    @staticmethod
    def has_completed_project_build_run(project_id: str) -> bool:
        """
        Whether the project already has a real completed build run.
        Integration-interrupted runs should be stored with a non-completed status.
        """
        try:
            response = (
                supabase.table("project_build_run")
                .select("id")
                .eq("project_id", project_id)
                .eq("status", "completed")
                .limit(1)
                .execute()
            )
            return bool(response.data)
        except Exception as e:
            logger.error(func_name="has_completed_project_build_run", msg=f"Error checking project build runs: {e}")
            return False

    @staticmethod
    def get_active_integration_info(
        project_id: str,
        integration_name: str
    ) -> Optional[dict[str, ProjectIntegrationSchema]]:
        """Get list of integrations for a specific project"""
        try:
            response = (
                supabase.table("project_integration")
                .select("*")
                .eq("project_id", project_id)
                .eq("integration_name", integration_name.lower())
                .eq("is_active", True)
                .single()
                .execute()
            )
            return response.data
            
        except Exception as e:
            print(f"Error getting integration info for {integration_name}: {e}")
            return None

    @staticmethod
    async def insert_agent_task(
        task_type: str,
        instructions: str,
        instruction_summary: List[str],
        context: "TaskContext",
        thread_id: str,
        project_id: str,
        contract: Optional["BackendContract"],
        parent_task_id: Optional[int]
    ) -> int:
        """
        Inserts a row into agent_tasks and returns the generated 'id'.
        """
        try:
            payload = {
                "type": task_type,
                "instructions": instructions,
                "instruction_summary": instruction_summary,
                "context": context.model_dump(),
                "contract": contract.model_dump() if contract else None,
                "parent_task_id": parent_task_id,
                "thread_id": thread_id,
                "project_id": project_id
            }

            res = supabase.table("agent_tasks").insert(payload).execute()
            if not res.data or len(res.data) == 0:
                raise Exception("Supabase returned no insert data for agent task insertion")

            inserted_row = res.data[0]   # first row of results
            return inserted_row["id"]    # <-- this is your auto-increment PK
        except Exception as e:
            logger.error(func_name="insert_agent_task", msg=f"{res.error}")
            raise Exception(f"Database insert failed: {e}")

    @staticmethod
    def get_latest_snapshot(project_id: str) -> dict | None:
        """
        Get the most recent snapshot for a project.
        
        Returns:
            Snapshot metadata dict or None if not found
        """
        try:
            result = supabase.table('project_webcontainer_snapshots')\
                .select('*')\
                .eq('project_id', project_id)\
                .order('created_at', desc=True)\
                .limit(1)\
                .execute()
            
            if result.data and len(result.data) > 0:
                return result.data[0]
            return None
            
        except Exception as e:
            print(f"Error fetching snapshot metadata: {e}")
            return None
    
    @staticmethod
    def snapshot_exists(project_id: str) -> bool:
        """
        Quick check if any snapshot exists for a project.
        """
        snapshot = DatabaseOperations.get_latest_snapshot(project_id)
        return snapshot is not None
    
    @staticmethod
    def get_production_deployment(
        project_id: str,
    ) -> Optional[UserProductionDeployment]:
        try:
            response = (
                supabase.table("user_production_deployment")
                .select("*")
                .eq("project_id", project_id)
                .single()
                .execute()
            )

            if response.data:
                # Convert dict to Pydantic model
                return UserProductionDeployment(**response.data)
            return None

        except Exception as e:
            print(f"Error getting project: {e}")
            return None

    @staticmethod
    def file_record_pinecone_insert(
        user_id: str,
        project_id: str,
        pinecone_record_id: str,
        file_record: FileMetadata
    ) -> bool:
        """
        Inserts a row into file record pinecone table. Records the vector records of user project files
        we store in supabase.
        """
        try:
            payload = {
                "pinecone_record_id": pinecone_record_id,
                "user_id": user_id,
                "project_id": project_id,
                "file_path": file_record["file_path"],
                "purpose": file_record["purpose"],
                "features": file_record["features"],
                "keywords": file_record["keywords"],
                "defined_symbols": file_record["defined_symbols"],
                "dependencies": file_record["dependencies"]
            }

            res = supabase.table("file_record_pinecone").insert(payload).execute()
            if not res.data:
                logger.error(
                    func_name="file_record_pinecone_insert",
                    msg="Insert returned no data",
                )
                return False

            return True

        except Exception as e:
            logger.error(
                func_name="file_record_pinecone_insert",
                msg=f"DB insert failed (non-fatal): {e}",
            )
            return False
    
    @staticmethod
    def update_production_deployment(
        project_id: str,
        updates: dict[str, Any]
    ) -> Optional[UserProductionDeployment]:
        """
        Update one or more columns in user_production_deployment for a given project_id.
        
        Example:
            update_production_deployment("abc123", {
                "last_deploy_status": "success",
                "last_deploy_at": datetime.utcnow().isoformat(),
            })
        """
        try:
            # Validate fields against schema
            # invalid_fields = [key for key in updates.keys() if key not in UserProductionDeployment.model_fields]
            # if invalid_fields:
            #     raise ValueError(f"Invalid column(s): {', '.join(invalid_fields)}")

            response = (
                supabase.table("user_production_deployment")
                .update(updates)
                .eq("project_id", project_id)
                .execute()
            )

            if not response.data:
                print(f"No production deployment found for project {project_id}")
                return None

            return UserProductionDeployment(**response.data[0])

        except Exception as e:
            print(f"Error updating production deployment: {e}")
            return None

    @staticmethod
    def insert_user_production_deployment_history(
        data: UserProductionDeploymentHistory
    ) -> Optional[UserProductionDeploymentHistory]:
        """
        Insert a row
        """
        try:
            response = (
                supabase.table("user_production_deployment_history")
                .insert(data.model_dump(mode="json"))
                .execute()
            )
            # 🔍 Check if Supabase returned an error-like empty response
            if not response.data or len(response.data) == 0:
                return None

            return UserProductionDeploymentHistory(**response.data[0])

        except Exception as e:
            print(f"Error inserting to production deployment history: {e}")
            return None
