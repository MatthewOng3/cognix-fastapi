from __future__ import annotations
import json
import os
from typing import List

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.database.operations import DatabaseOperations
from app.database.schemas import ProjectIntegrationSchema
from app.services.github.repo_manager import RepoManager
from app.services.pinecone.types import FileMetadataToolArgs

SUPABASE_MIGRATIONS_DIR = "supabase/migrations"

@tool
def check_supabase_status(config: RunnableConfig[ToolRuntimeArgs]) -> bool:
    """
    :Description:
        Check if Supabase is properly configured and enabled, and secrets are setup. Checks project integration table if integration has completed, 
        if we have project URL, and if we have the 3 ENVs needed to work with supabase:
            1. SUPABASE_URL
            2. SUPABASE_ANON_KEY
            3. SUPABASE_SERVICE_KEY

        It should only be called on the first time the agent needs to build supabase migrations and from then on, agent should
        be aware it already exists. 
    :Returns:
        Returns the status and raises error if no ENV variables set during the integration completion step.
    """
    #TODO Potentially have agent call it every time but add a check here to exit early if already checked status before in previous runs
    FUTURE_MESSAGE = """❌ Supabase is not configured. 
    To enable Supabase, you need to provide your project credentials:"""
    
    project_id = config["configurable"]["project_id"]

    # 1. First check if supabase integration has been completed
    user_integrations = DatabaseOperations.get_project_integrations(project_id) or []
    # Parse into schemas (optional, but safer than raw dicts)
    user_integrations = [ProjectIntegrationSchema(**row) for row in user_integrations]
    
    # Filter to supabase + active + completed
    filtered = [
        i for i in user_integrations
        if i.integration_name.strip().lower() == "supabase"
        and i.is_active
        and i.status.lower() == "completed"
    ]

    # No supabase integration completed
    if not filtered:
        #TODO Potentially trigger or return a message saying do integration, or even create integration here
        return False 

    # 2. Check if supabase secrets have been recorded.
    project_secrets = DatabaseOperations.get_decrypted_secrets(project_id)

    # Normalize to set of just the name part after "project::"
    secret_names = {
        s["secret_name"].split("::")[-1].strip() for s in project_secrets
    }
    
    required = {"SUPABASE_ANON_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_KEY"}
    missing = required - secret_names

    if missing:
        print(f"Missing Supabase secrets: {missing}")
        return False

    return True

def get_supabase_migrations(config: RunnableConfig) -> list[str]:
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        migration_files = repo_manager.get_files_in_directory(SUPABASE_MIGRATIONS_DIR)
        return [f for f in migration_files if f.endswith(".sql")]
    except Exception as e:
        print("Error (get_supabase_migrations)", e)
        return []

@tool()
def list_supabase_migrations(config: RunnableConfig) -> str:
    """
    :Description:
        List all available Supabase migration files in the supabase/migrations directory.

    :Returns:
        String format of all supabase migration files in the repository
    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        migration_files = get_supabase_migrations(config)

        if not migration_files:
            return json.dumps({
                "migrations": [],
                "message": "No SQL migration files found"
            })

        migrations_output = []
        for fpath in sorted(migration_files):
            abs_path = os.path.join(repo_manager.local_path, fpath)
            try:
                with open(abs_path, "r", encoding="utf-8") as file:
                    content = file.read().strip()
                migrations_output.append({
                    "file": fpath,
                    "content": content
                })
            except Exception as e:
                migrations_output.append({
                    "file": fpath,
                    "content": f"⚠️ Error reading file: {e!s}"
                })

        final_output = {
            "migrations": migrations_output,
            "count": len(migration_files)
        }

        print("[list_supabase_migrations] Returning migration file contents as JSON.", final_output)
        return json.dumps(final_output, ensure_ascii=False, indent=2)

    except Exception as e:
        return json.dumps({
            "error": f"Unable to read Supabase migrations. Error: {e!s}"
        })

@tool()
def create_supabase_migration(migration_name: str, sql_content: str, purpose: str, features: List[str], keywords: List[str], config: RunnableConfig) -> str:
    """
    :Description:
    
        Use this tool to create database migrations for schema changes, data transformations,
        or database function/trigger definitions. Migrations are automatically numbered sequentially.

    Args:
    ----
        migration_name: Name for the migration without the numeric prefix. (e.g., 'create_users_table' and NOT '001_create_users_table')
        sql_content: The SQL content for the migration


    IMPORTANT: Always provide purpose, features, and keywords metadata to enable other agents
    to find relevant migrations when working on related database features.

    Args:
    ----
        migration_name: Descriptive name for the migration without numeric prefix.
            Use snake_case and be specific about what the migration does.
            Examples:
            - "create_profiles_table" (not "001_create_profiles_table")
            - "add_subscription_tier_to_users"
            - "create_handle_new_user_trigger"
            - "add_posts_rls_policies"
            - "alter_subscriptions_add_stripe_fields"
        
        sql_content: Complete SQL content for the migration.
            Must be valid PostgreSQL syntax. Include:
            - CREATE/ALTER/DROP TABLE statements
            - Index creation for performance
            - RLS (Row Level Security) policies
            - Functions and triggers
            - Initial data inserts if needed
            
            Best practices:
            - Use explicit schema names (public.table_name)
            - Add helpful SQL comments for complex logic
            - Include rollback-safe statements when possible
            - Test SQL syntax before creating migration
        
        purpose: One or two sentences describing what this migration accomplishes.
            Explain WHAT changes are made and WHY they're needed.
            
            Examples:
            - "Creates user profiles table with username, avatar, and bio fields, includes RLS policies for secure access"
            - "Adds subscription tier column to profiles table for tracking user subscription levels (free/pro/enterprise)"
            - "Creates trigger function that automatically creates a profile entry when a new user signs up"
            - "Adds row-level security policies to posts table ensuring users can only modify their own content"

            
            Focus on business/feature context, not just technical details.
        
        features: High-level product features this migration supports (2-5 features).
            Think: What app features depend on this database change?
            
            Examples:
            - ["user-profiles", "database", "security"] for profiles table
            - ["subscriptions", "payments", "user-management"] for subscription fields
            - ["user-onboarding", "automation", "database"] for signup triggers
            - ["content-management", "security", "authorization"] for posts RLS
            - ["database", "schema", "data-integrity"] for generic schema changes
            
            Use lowercase with hyphens for multi-word features.
        
        keywords: 5-10 searchable terms developers would use to find this migration.
            Include:
            - Table names affected ("profiles", "users", "subscriptions", "posts")
            - Operation type ("create", "alter", "add", "drop")
            - Database objects ("table", "column", "index", "trigger", "function")
            - Security features ("rls", "policy", "security")
            - Related technologies ("postgres", "supabase", "plpgsql")
            - Feature domains ("auth", "payments", "content")
            
            Examples:
            - ["profiles", "users", "table", "migration", "rls", "postgres", "schema"]
            - ["subscription", "tier", "payments", "alter-table", "column", "billing"]
            - ["trigger", "function", "automation", "user-creation", "plpgsql", "signup"]
            - ["posts", "rls", "security", "policies", "authorization", "content"]

    Returns:
    -------
        Success message with the created file path

    Migration Naming Conventions:
    -----------------------------
        ✓ create_[table]_table - Creates a new table
        ✓ alter_[table]_add_[column] - Adds column to existing table
        ✓ add_[feature]_to_[table] - Adds feature-related fields
        ✓ create_[name]_function - Creates database function
        ✓ create_[name]_trigger - Creates database trigger
        ✓ add_[table]_rls_policies - Adds Row Level Security
        ✓ add_[table]_indexes - Adds performance indexes
        ✓ drop_[object]_[name] - Removes database object
        
        ✗ migration_1 - Not descriptive
        ✗ update_db - Too vague
        ✗ fix - Doesn't explain what's fixed

    SQL Content Best Practices:
    ---------------------------
        1. Always specify schema: public.table_name (not just table_name)
        2. Use UUID for primary keys with gen_random_uuid()
        3. Add created_at/updated_at timestamps
        4. Include RLS policies for user-facing tables
        5. Create indexes for foreign keys and frequently queried columns
        6. Add CHECK constraints for enum-like columns
        7. Use ON DELETE CASCADE/SET NULL appropriately
        8. Comment complex SQL logic

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        #Set sequential migration numbers for the scripts
        migration_number = f"{len(get_supabase_migrations(config)) + 1:03d}"
        filename = f"{migration_number}_{migration_name}.sql"
        file_path = f"{SUPABASE_MIGRATIONS_DIR}/{filename}"

        print(f"[create_supabase_migration]: Migration file path created: {file_path}")
        # Create the migration file
        repo_manager.create_file(file_path, sql_content, FileMetadataToolArgs(file_path=file_path, purpose=purpose, features=features, keywords=keywords, content=sql_content))
        print(f"[create_supabase_migration]: Successfully created migration script.")
        return f"Created Supabase Migration<file_path>{file_path}</file_path>"
    except Exception as e:
        raise f"Error creating migration: {e!s}"


@tool()
def edit_supabase_migration(migration_name: str, new_sql_content: str, config: RunnableConfig) -> str:
    """
    :Description:
        Edit an existing Supabase migration script.

    Args:
    ----
        migration_name: Name of the migration file and not the full path (e.g., '001_create_users.sql' IS expected and NOT 'supabase/migrations/001_create_users.sql')
        new_sql_content: The new SQL content for the migration

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        file_path = f"{SUPABASE_MIGRATIONS_DIR}/{migration_name}"
        print(f"[edit_supabase_migration]: Editing migration file: {file_path}")
        # Check if file exists
        if not repo_manager.file_exists(file_path):
            return f"Migration file not found: {migration_name}"

        # Edit the migration file
        repo_manager.edit_file(file_path, new_sql_content)
        print(f"[edit_supabase_migration]: Successfully edited migration file. ")
        return f"Edited Supabase migration<file_path>{file_path}</file_path>"
    except Exception as e:
        return f"Error editing migration: {e!s}"


