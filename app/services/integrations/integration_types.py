from enum import Enum

class IntegrationService(str, Enum):
    SUPABASE = "supabase"

ACCEPTED_INTEGRATIONS = [
    {"service_name": IntegrationService.SUPABASE.value, "description": "A hosted Postgres database + auth + storage backend"}
]