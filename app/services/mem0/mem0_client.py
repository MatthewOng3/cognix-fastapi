
from mem0 import MemoryClient

from app.config import settings



mem0_client = MemoryClient(api_key=settings.MEM0_API)

def get_mem0_client():
    """Get the mem0 client instance"""
    return mem0_client
