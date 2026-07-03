from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from app.database.operations import DatabaseOperations


@tool()
def get_product_document(config: RunnableConfig) -> str:
    """
    :Description:
        
    """
    try:
        project_id = config["configurable"]["project_id"]
        product_doc = DatabaseOperations.get_product_doc(project_id)
        if not product_doc:
            return f"Error retrieving product document"
        print("PRODUCT DOC RETRIEVED TOOL", product_doc)
        return product_doc
    except Exception as e:
        return f"Error retrieving product document : {e!s}"
