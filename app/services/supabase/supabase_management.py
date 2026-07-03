from typing import Any, Dict, List, Optional, TypedDict, Union
import httpx
from app.config import settings
from app.database.operations import DatabaseOperations, Secret
from app.supabase.server import supabase
from datetime import datetime, timezone, timedelta

from app.util.encryption.encryption import EncryptionService
from app.util.logger import AppLogger


# Constants for standardized Supabase env names
SUPABASE_URL = "SUPABASE_URL"
SUPABASE_ANON_KEY = "SUPABASE_ANON_KEY"
SUPABASE_SERVICE_KEY = "SUPABASE_SERVICE_KEY"

NEXT_PUBLIC_SUPABASE_URL = "NEXT_PUBLIC_SUPABASE_URL"
NEXT_PUBLIC_SUPABASE_ANON_KEY = "NEXT_PUBLIC_SUPABASE_ANON_KEY"
NEXT_SUPABASE_SERVICE_KEY = "NEXT_SUPABASE_SERVICE_KEY"

REQUIRED_SUPABASE_SECRET_KEYS=[NEXT_PUBLIC_SUPABASE_URL, NEXT_PUBLIC_SUPABASE_ANON_KEY, NEXT_SUPABASE_SERVICE_KEY]
SUPABASE_SECRET_KEYS = [SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_KEY]
NEXTJS_SECRET_KEYS = [NEXT_PUBLIC_SUPABASE_URL, NEXT_PUBLIC_SUPABASE_ANON_KEY, NEXT_SUPABASE_SERVICE_KEY]

class SupabaseMetadata(TypedDict):
    """Schema for Supabase Metadata we store from Supabase connection table"""
    id: str
    ref: str
    name: str 
    region: str
    status: str
    project_url: str
    organization_id: str
    db_encrypted_password: str
    connection_string: str

class SupabaseManagement:
    """Supabase Management Api"""
    
    def __init__(self, access_token: str, cognix_project_id: str):
        self.access_token = access_token
        self.cognix_project_id = cognix_project_id
        self.SUPABASE_MANAGEMENT_URL = "https://api.supabase.com"
        self.logger = AppLogger("app/services/supabase/supabase_management -- SUPABASE", cognix_project_id)

    def get_decrypted_connection_string(
        self,
        connection_string_template: str,
        encrypted_password: str,
        encryption_service: Optional[EncryptionService] = None
    ) -> str:
        """
        Replace [YOUR-PASSWORD] placeholder with decrypted password.
        
        Args:
            connection_string_template: Connection string with [YOUR-PASSWORD] placeholder
                e.g., 'postgresql://postgres.xyz:[YOUR-PASSWORD]@aws-1-us-east-1.pooler.supabase.com:6543/postgres'
            encrypted_password: Base64-encoded encrypted password
            encryption_service: Optional EncryptionService instance (creates new one if None)
        
        Returns:
            Connection string with actual password
            
        Example:
            >>> conn_str = 'postgresql://postgres.xyz:[YOUR-PASSWORD]@host.com:6543/postgres'
            >>> encrypted_pw = 'base64encodedstring...'
            >>> result = get_decrypted_connection_string(conn_str, encrypted_pw)
            >>> print(result)
            'postgresql://postgres.xyz:my_actual_password@host.com:6543/postgres'
        """
        if encryption_service is None:
            encryption_service = EncryptionService()
        
        # Decrypt the password
        decrypted_password = encryption_service.decrypt(encrypted_password)
        
        # Replace placeholder with actual password
        connection_string = connection_string_template.replace('[YOUR-PASSWORD]', decrypted_password)
        print("Replaced placeholder connection string", connection_string)
        return connection_string

    async def get_supabase_connection_string_from_db(self) -> Optional[str]:
        """
        Fetch and decrypt Supabase connection string from database.
        
        """
        try:
            # Initialize encryption service
            encryption_service = EncryptionService()
            
            # Fetch from database (example query)
            # You would replace this with your actual database query
            project_integration = DatabaseOperations().get_project_integration(self.cognix_project_id, 'supabase')
             
            if not project_integration:
                return None

            metadata:SupabaseMetadata = project_integration['metadata']
 
            conn_template = metadata['connection_string']
            encrypted_password = metadata['db_encrypted_password']
            
            # Decrypt and build full connection string
            connection_string = self.get_decrypted_connection_string(
                conn_template,
                encrypted_password,
                encryption_service
            )

            return connection_string
            
        except Exception as e:
            print(f"Error getting connection string: {e}")
            self.logger.error("get_supabase_connection_string_from_db", msg=f"Error getting connection string: {e}")
            return None

    async def refresh_access_token(self, project_id: str, refresh_token: str, project_ref: str) -> Optional[str]:
        """
        Refreshes a user's Supabase OAuth access token using their refresh_token,
        then updates the project_integration table.

        Args:
            project_id -> Cognix project id
            project_ref -> Project Ref of user's supabase project
        """
        print(f"[refresh_access_token] Attempting to refresh user token... ProjectId: {project_id}, Refresh Token: {refresh_token}, Project Ref: {project_ref}")

        try:
            if not refresh_token:
                print("[refresh_access_token] No refresh_token given.")
                return None
  
            
            auth_url = f"https://api.supabase.com/v1/oauth/token"
           
            # 🔄 Make the POST request to refresh the access token
            async with httpx.AsyncClient(timeout=90.0) as client:
                resp = await client.post(
                    auth_url,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                        "client_id": settings.OAUTH_SUPABASE_CLIENT_ID,
                        "client_secret": settings.OAUTH_SUPABASE_CLIENT_SECRET,
                    },
                )

            if resp.status_code != 201:
                print("[refresh_access_token] Token refresh failed:", resp.status_code, resp.text)
                return None

            tokens = resp.json()
            print("[refresh_access_token] Received new tokens", tokens)

            # 3. Compute expiry timestamp
            expires_in = tokens.get("expires_in", 86400)
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

            # 4. Update DB with new tokens
            update_resp = supabase.table("project_integration").update({
                "access_token": tokens["access_token"],
                "refresh_token": tokens.get("refresh_token", refresh_token),
                "token_expires_at": expires_at.isoformat(),
                "token_expires_in": expires_in,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }).eq("project_id", project_id).eq("service_project_id", project_ref).execute()

            print("[refresh_access_token] Updated project_integration:", update_resp)

            # 5. Update local instance
            self.access_token = tokens["access_token"]
            return self.access_token

        except Exception as e:
            print("[refresh_access_token] Error refreshing token:", e)
            return None

    async def check_token_validity(self, project_id: str) -> Optional[str]:
        """
        Check if the current access token is still valid.
        If expired, refresh it automatically.
        """
        try:
            data = supabase.table("project_integration").select(
                "access_token, token_expires_at, refresh_token", "service_project_id"
            ).eq("project_id", project_id).eq("integration_name", "supabase").single().execute()

            if not data.data:
                print("[_check_token_validity] No token found for project.")
                return None

            row = data.data
            expires_at_str = row.get("token_expires_at")
            if not expires_at_str:
                print("[_check_token_validity] No expiration timestamp found.")
                return None

            expires_at = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc)
            print("[check_token_validity]:  Row Data", row)
            if now >= expires_at:
                print("[_check_token_validity] Token expired. Refreshing...")
                new_token = await self.refresh_access_token(project_id, row.get("refresh_token"), row.get("service_project_id"))
                return new_token

            print("[_check_token_validity] Token still valid.")
            self.access_token = row["access_token"]
            return None

        except Exception as e:
            print("[_check_token_validity] Error checking token:", e)
            return None

    @staticmethod
    def get_supabase_env_vars(project_id: str, with_values: bool = False) -> Union[List[Secret], List[str]]:
        """
        :Description:
            Since we store user supabase keys as {project_id}::{secret_name}, we want to make sure the naming conventions
            suit the NextJS repo the AI agents build and input the env vars. For example if the user project creates a supabase client
            in NextJS, the AI agent will name the env variables as like NEXT_PUBLIC_SUPABASE_URL, NEXT_PUBLIC_SUPABASE_ANON_KEY etc.

        :Args:
            project_id -> Project Id of their cognix project
            with_values -> Flag indicating if retrieving decrypted secret values along with their secret names. 

        :Return:
          
        """
        
        # 1️⃣ Get decrypted secrets from DB
        secrets: List[Secret] = DatabaseOperations.get_decrypted_secrets(
            project_id=project_id
        )
        print("[get_supabase_env_vars] Secrets Returned", secrets)

        if not secrets:
            print(f"[get_supabase_env_vars] No secrets found for project {project_id}")
            return []

        # 2️⃣ Build a lookup for convenience
        # secret_map = {s["secret_name"].upper(): s["secret_value"] for s in secrets}
        # print("[get_supabase_env_vars] Secret Map:", secret_map)
        # # 3️⃣ Prepare result container
        # result: List[Secret] = []
  
        # # 4️⃣ For each canonical Supabase key, add both the base and NEXT-prefixed variants
        # for base_key, next_key in zip(SUPABASE_SECRET_KEYS, NEXTJS_SECRET_KEYS):
        #     print(f"BASE KEY: {base_key}, NEXT KEY: {next_key}")
        #     base_value = secret_map.get(base_key)
            
        #     if not base_value:
        #         print(f"[get_supabase_env_vars] Missing {base_key} in secrets")
        #         continue

        #     # Append the original
        #     result.append({"secret_name": base_key, "secret_value": base_value})

        #     # Append duplicated NEXT-prefixed variant
        #     result.append({"secret_name": next_key, "secret_value": base_value})

        # 5️⃣ Return shape depending on `withValues`
        if with_values:
            return  secrets
        else:
            return [s["secret_name"] for s in secrets]

    @staticmethod
    def get_supabase_env(project_id: str, with_values: bool = False) -> Union[List[Secret], List[str]]:
        """
        :Description:
            This is the version where we expect vault secret name to directly reflect what the AI agent calls, so the Next Public versions. 

        :Args:
            project_id -> Project Id of their cognix project
            with_values -> Flag indicating if retrieving decrypted secret values along with their secret names. 

        :Return:
          
        """
        # 1️⃣ Get decrypted secrets from DB
        secrets: List[Secret] = DatabaseOperations.get_decrypted_secrets(
            project_id=project_id
        )

        if not secrets:
            print(f"[get_supabase_env] No secrets found for project {project_id}")
            return []
 
        # 5️⃣ Return shape depending on `withValues`
        if with_values:
            return secrets
        else:
            return [s["secret_name"] for s in secrets]

    async def get_user_project(self,
        project_ref: str
    ) -> dict[str, Any]:
        """Insert a chat message into the database"""

        url = f"{self.SUPABASE_MANAGEMENT_URL}/v1/projects/{project_ref}"

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }
        
        print("[get_user_project] URL AND ACCESS TOKEN", url, self.access_token)
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"Failed to fetch project {project_ref}: {resp.status_code} {resp.text}"
                    )
                return resp.json()
        except Exception as e:
            print("[SupabaseManagement] Error retrieving user project through management api: ", e)
            return None
    
    async def list_poolers(self, project_ref: str) -> Dict[str, Any]:
        url = f"{self.SUPABASE_MANAGEMENT_URL}/v1/projects/{project_ref}/config/database/pooler"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers={
                "Authorization": f"Bearer {self.access_token}",
                "Accept": "application/json"
            })
            resp.raise_for_status()
            return resp.json()

    async def apply_migration(self, project_ref: str, name: str, query: str | None = None) -> Dict[str, Any]:
        """
        Only available to select partners, might need approval
        """
        url = f"{self.SUPABASE_MANAGEMENT_URL}/v1/projects/{project_ref}/database/migrations"
        print("[apply_migration] URL: ", url)
        test_query = "CREATE TABLE IF NOT EXISTS test_table (id SERIAL PRIMARY KEY, created_at TIMESTAMPTZ DEFAULT NOW());"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url,
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json"
                },
                json={
                    "name": name,
                    "query": test_query
                }
            )
            resp.raise_for_status()
            return resp.json()