import uuid
from fastapi import APIRouter, HTTPException
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from app.agent.builder.config import REASONING_LLM_MODEL
from app.agent.planner.planner_agent_graph import PlannerAgentGraph
 
from app.database.operations import DatabaseOperations
from app.database.schemas import MessageRole
from app.models.chat import ChatUserMessageRequest
from app.util.types.api import ApiResponse

router = APIRouter()

class PlannerChatData(BaseModel):
    message_id: int
    chat_session_id: str
    content: str
    role: str
    created_at: str
    product_markdown_doc: str | None

@router.post("/generate-doc", response_model=ApiResponse)
async def planning_chat(request: ChatUserMessageRequest) -> ApiResponse:
    """
    @Description:
        Route when user sends message to generate PRD, converses with user refining their product vision, and
        eventually using the information discussed to generate markdown text to be inserted into the product requirement document. 
    @Params:
        chat_session_id: str
        project_id: str
        content: str
        user_id: str
        product_doc: str | None
    @Returns:
        ChatResponse:
            - message: str
            - status: str
    """
    # Validate required fields
    if not request.user_id or request.user_id.strip() == "":
        raise HTTPException(status_code=400, detail="user_id is required and cannot be empty")

    if not request.message or request.message.strip() == "":
        raise HTTPException(status_code=400, detail="message is required and cannot be empty")

    # Additional validation for NextJS specific cases
    if request.user_id in [None, "", "undefined", "null"]:
        raise HTTPException(status_code=400, detail="user_id cannot be null, undefined, or empty")

    if request.message in [None, "", "undefined", "null"]:
        raise HTTPException(status_code=400, detail="message cannot be null, undefined, or empty")

    message, user_id = request.message, request.user_id
    chat_session_id = request.chat_session_id
    project_id = request.project_id
    product_doc = request.product_doc
    thread_id = str(uuid.uuid4())

    try:
        #2. Access relevant memory for context on existing codebase, knowledge base, and other relevant information
        planner_agent = PlannerAgentGraph(product_doc=product_doc, user_id=user_id, project_id=project_id, chat_session_id=chat_session_id, thread_id=thread_id)
        planner_agent_res = await planner_agent.ainvoke(message)
        #AI response
        ai_response = planner_agent_res.product_agent_response

        #Insert AI response into database
        insert_chat_res = await DatabaseOperations.insert_chat_message(
            chat_session_id=chat_session_id,
            content=ai_response,
            role=MessageRole.AI,
        )

        return ApiResponse(success=True, data=PlannerChatData(
            content=ai_response,  # Use the string directly
            role="AI",
            chat_session_id=chat_session_id,
            message_id=insert_chat_res["message_id"],
            created_at=insert_chat_res["created_at"],
            product_markdown_doc=planner_agent_res.markdown_doc
        ))
    except Exception as e:
        return ApiResponse(
            success=False,
            data=PlannerChatData(
                content=str(e),
                role="AI",
                chat_session_id=request.chat_session_id,
                message_id=None,
                created_at=None,
                product_markdown_doc=None
            )
        )