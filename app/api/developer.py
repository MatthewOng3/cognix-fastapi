from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.agent.developer import create_developer_agent
from app.database.operations import DatabaseOperations
from app.database.schemas import MessageRole
from app.models.chat import ChatUserMessageRequest
from app.util.types.api import ApiResponse

router = APIRouter()

class DeveloperChatData(BaseModel):
    message_id: int
    chat_session_id: str
    content: str
    created_at: str


@router.post("/developer", response_model=ApiResponse)
async def developer_chat(request: ChatUserMessageRequest) -> ApiResponse:
    """@Description:
        Retrieve user message sent from NextJS server to be processed by the Builder AI.
    @Params:
        chat_session_id: str
        project_id: str
        content: str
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
    chat_session_id = request.chat_session_id  # This is now guaranteed to be a str
    project_id = request.project_id

    developer_result = create_developer_agent().invoke(message)

    print("DEVELOPER RESULT STATE", developer_result)
    #Builder workflow response
    ai_response = developer_result["messages"][-1].content

    #Insert AI response into database
    insert_chat_res = await DatabaseOperations.insert_chat_message(
        chat_session_id=chat_session_id,
        content=ai_response,
        role=MessageRole.AI,
    )

    return ApiResponse(success=True, data=DeveloperChatData(
        content=ai_response,  # Use the string directly
        chat_session_id=chat_session_id,
        message_id=insert_chat_res["message_id"],
        created_at=insert_chat_res["created_at"],
    ))
