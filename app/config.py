import os
from dotenv import load_dotenv
from typing import Optional

# Load environment variables from .env file
load_dotenv()

class Environment(str):
    DEVELOPMENT = "development"
    PRODUCTION = "production"

class AppConfig:
    """Application configuration per environment"""
    def __init__(
        self,
        app_base_url: str,
        app_api_url: str,
        supabase_url: str,
        supabase_service_key: str
    ):
        #ENV
        self.ENV=os.getenv("ENV")
        #Base Cognix App
        self.COGNIX_BASE_URL = app_base_url
        self.COGNIX_API_URL = app_api_url

        #Encryption key
        self.ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")

        #Supabase
        self.SUPABASE_URL = supabase_url
        self.SUPABASE_SERVICE_KEY = supabase_service_key

        #Open router
        self.OPENROUTER_ORG_API=os.getenv("OPEN_ROUTER_API_PERSONAL")
        self.OPENROUTER_PERSONAL_API=os.getenv("OPEN_ROUTER_API")

        #LLM Memory
        self.ZEP_API=os.getenv("ZEP_API")
        self.MEM0_API=os.getenv("MEM0_API_KEY")

        #Github
        self.GITHUB_PAT=os.getenv("GITHUB_COGNIX_WORKER_PAT")

        #Pinecone
        self.PINECONE_API=os.getenv("PINECONE_API_KEY")

        #Dockerhub
        self.DOCKERHUB_USERNAME=os.getenv("DOCKERHUB_USERNAME")
        self.DOCKERHUB_TOKEN=os.getenv("DOCKERHUB_TOKEN")

        #Ngrok
        self.NGROK_URL=os.getenv("NGROK_URL")

        #OAuth
        self.OAUTH_SUPABASE_CLIENT_ID=os.getenv("OAUTH_SUPABASE_CLIENT_ID")
        self.OAUTH_SUPABASE_CLIENT_SECRET=os.getenv("OAUTH_SUPABASE_CLIENT_SECRET")
        #print("SUPABASE CLIENT SECRET OAUTH:", os.getenv("OAUTH_SUPABASE_CLIENT_SECRET"))
        #Logfire
        self.LOGFIRE_PROD_TOKEN=os.getenv("LOGFIRE_TOKEN")

        #Dokku-user apps
        self.DOKKU_HOST="dokku-ocean.cognix.live"
        self.DEPLOY_USER="deploy"
        self.DOKKU_DEPLOY_SSH=os.getenv("DOKKU_DEPLOY_SSH")

        #SSH for dokku user acc
        self.DOKKU_USER_SSH=os.getenv("DOKKU_USER_SSH")
        #print("LOGFIRE TOKEN:", os.getenv("LOGFIRE_TOKEN"))
        

# --- CONFIGURATION FOR EACH ENVIRONMENT ---
CONFIG: dict[str, AppConfig] = {
    Environment.DEVELOPMENT: AppConfig(
        app_base_url=os.getenv("NGROK_URL", "http://localhost:3000"),
        app_api_url=os.getenv("NEXTJS_BACKEND_DEV"),
        supabase_url=os.getenv("DEV_SUPABASE_URL"),
        supabase_service_key=os.getenv("DEV_SUPABASE_SERVICE_KEY")
    ),
    Environment.PRODUCTION: AppConfig(
        app_base_url=os.getenv("NEXTJS_PROD", "https://cognix.live"),
        app_api_url=os.getenv("NEXTJS_BACKEND_PROD"),
        supabase_url=os.getenv("PROD_SUPABASE_URL"),
        supabase_service_key=os.getenv("PROD_SUPABASE_SERVICE_KEY")
    ),
}

# --- HELPER TO GET CURRENT ENV CONFIG ---
def get_config() -> AppConfig:
    env = os.getenv("ENV", Environment.DEVELOPMENT)
    if env not in CONFIG:
        env = Environment.DEVELOPMENT
    return CONFIG[env]

# --- GLOBAL INSTANCE ---
settings = get_config()
