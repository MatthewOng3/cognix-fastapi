
from app.models.chat import ChatResponse, ChatUserMessageRequest


async def handle_builder_chat(request: ChatUserMessageRequest, mode: str = "chat") -> ChatResponse:
    """Handle chat requests for the Builder AI
    
    Args:
    ----
        request: The chat request containing user message
        mode: The mode of operation ("chat" or "code_generation")
    
    Returns:
    -------
        ChatResponse with AI-generated response

    """
    try:
        # TODO: Implement actual AI logic here
        # For now, return a simple echo response for testing

        if mode == "code_generation":
            response_message = f"Code generation mode: {request.message}"
        else:
            response_message = f"Builder AI response: {request.message}"

        return ChatResponse(
            message=response_message,
            success=True,
            metadata={
                "mode": mode,
                "user_id": request.user_id,
                "session_id": request.session_id,
            },
        )

    except Exception as e:
        return ChatResponse(
            message="An error occurred while processing your request",
            success=False,
            error=str(e),
        )
