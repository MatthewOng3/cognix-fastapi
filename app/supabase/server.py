import os
from dotenv import load_dotenv

from supabase import Client, ClientOptions, create_client

from app.config import settings

load_dotenv()

url  = settings.SUPABASE_URL
key  = settings.SUPABASE_SERVICE_KEY

opts = ClientOptions()
 
if url is not None and key is not None:
    supabase: Client = create_client(url, key, options=opts)
else:
    raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_KEY environment variables must be set")