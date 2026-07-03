import os
import asyncpg
from fastapi import FastAPI, HTTPException
from pathlib import Path

from app.database.operations import DatabaseOperations
from typing import TypedDict, Optional

from app.services.supabase.supabase_management import REQUIRED_SUPABASE_SECRET_KEYS, SUPABASE_SECRET_KEYS, SupabaseManagement

class SupabaseConfigStatus(TypedDict):
    success: bool
    access_token: Optional[str]
    project_ref: Optional[str]

MIGRATIONS_DIR = Path("supabase/migrations")

async def apply_migrations(db_url: str):
    conn = await asyncpg.connect(db_url)

    try:
        # Ensure migrations table exists
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS _supabase_migrations (
            id serial PRIMARY KEY,
            filename text UNIQUE NOT NULL,
            applied_at timestamptz DEFAULT now()
        );
        """)

        # Sort migration files
        files = sorted(MIGRATIONS_DIR.glob("*.sql"))

        for file in files:
            filename = file.name

            # Skip if already applied
            exists = await conn.fetchval(
                "SELECT 1 FROM _supabase_migrations WHERE filename=$1",
                filename
            )
            if exists:
                print(f"✅ Skipping already applied: {filename}")
                continue

            # Apply migration
            sql = file.read_text()
            print(f"🚀 Applying migration: {filename}")
            try:
                await conn.execute(sql)
                await conn.execute(
                    "INSERT INTO _supabase_migrations (filename) VALUES ($1)",
                    filename
                )
                print(f"✓ Migration applied: {filename}")
            except Exception as e:
                raise RuntimeError(f"❌ Failed migration {filename}: {e}")

    finally:
        await conn.close()

async def is_supabase_configured(project_id: str) -> SupabaseConfigStatus:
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
    
    #======= Retrieve all info needed from integration supabase project (Check project ref and access token) =======
    supabase_info = DatabaseOperations.get_active_integration_info(project_id, "supabase")
    # ← Guard here — if no integration row exists, bail early
    if not supabase_info:
        print("[is_supabase_configured]: No Supabase integration found for project")
        return {
            "success": False,
            "access_token": None,
            "project_ref": None
        }
        
    print("[run_supabase_migration]: Supabase Integration info retrieved", supabase_info)
    access_token = supabase_info.get("access_token")
    supabase_project_ref = supabase_info.get("service_project_id")

    if not access_token or not supabase_project_ref:
        print("[run_supabase_migrations]: No supabase access token or project ref set up")
        return {
            "success": False,
            "access_token": None,
            "project_ref": None
        }
    
    #2. Check if access token is still valid, if not refresh token and return new one
    mgmt = SupabaseManagement(access_token, project_id)
    new_token = await mgmt.check_token_validity(project_id)
    if new_token:
        access_token = new_token

    # 3. Check if supabase secrets have been recorded.
    project_secrets = DatabaseOperations.get_decrypted_secrets(project_id)

    # Normalize to set of just the name part after "project::"
    secret_names = {
        s["secret_name"].split("::")[-1].strip() for s in project_secrets
    }
    
    required = set(REQUIRED_SUPABASE_SECRET_KEYS)
    missing = required - secret_names
    
    if missing:
        print(f"Missing Supabase secrets: {missing}")
        return {
            "success": False,
            "access_token": access_token,
            "project_ref": supabase_project_ref
        }

    
    return {
        "success": True,
        "access_token": access_token,
        "project_ref": supabase_project_ref
    }