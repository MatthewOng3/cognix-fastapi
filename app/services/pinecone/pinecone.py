from pinecone import Pinecone
from app.config import settings


pc = Pinecone(api_key=settings.PINECONE_API)
file_index = pc.Index("project-code-files") #embedding_text is the field that contains data to embed
