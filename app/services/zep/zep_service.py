from zep_cloud.client import Zep

from app.config import settings

# Initialize Zep client using our settings
client = Zep(
    api_key=settings.ZEP_API,
)

def get_zep_client():
    """Get the Zep client instance"""
    return client
