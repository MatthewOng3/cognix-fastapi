 
from app.services.pinecone.pinecone import file_index


namespace_to_delete = "project_template_base_files"

# Delete all vectors in the namespace
file_index.delete(
    delete_all=True,
    namespace=namespace_to_delete
)

print(f"✅ Namespace '{namespace_to_delete}' cleared")
