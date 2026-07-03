from mem0 import MemoryClient
from app.config import settings

client = MemoryClient(api_key=settings.MEM0_API)
client.delete_all(project_id="c6941bcb-62fb-4d24-b7d2-9fc28872d1aa")
