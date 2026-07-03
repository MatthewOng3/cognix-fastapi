from typing import List, Dict, TypedDict, Union

import supabase
from app.services.supabase.supabase_management import SupabaseManagement

class Secret(TypedDict):
    secret_name: str
    secret_value: str


def get_user_project_envs(project_id: str, names_only: bool = False) -> Union[List[str], Dict[str, str]]:
    """
    Fetch and format user project secrets.

    Args:
        project_id (str): Project identifier.
        names_only (bool): If True, only return list of secret names.
                           If False, return dict[str, str] of name → value.

    Returns:
        Union[List[str], Dict[str, str]]: Depending on `names_only`.
    """
    
    supabase_env = SupabaseManagement.get_supabase_env_vars(
        project_id=project_id,
        with_values=not names_only
    )

   
    if not supabase_env:
        print(f"⚠️ No Supabase env vars found for project {project_id}")
        return [] if names_only else {}

    if names_only:
        #ecret_names = [s["secret_name"].strip() for s in supabase_env if s.get("secret_name")]
        print(f"✅ Loaded {len(supabase_env)} secret names for template rendering.")
        return supabase_env

    env_dict = {
        s["secret_name"].strip(): s["secret_value"]
        for s in supabase_env
        if s.get("secret_value") not in (None, "")
    }

    print(f"✅ Loaded {len(env_dict)} env vars for Docker build args.")
    return env_dict
