import asyncio
import json
from typing import List, Optional
import uuid
from collections.abc import AsyncGenerator

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from git import repo
import os
from langchain_core.messages import AIMessage, HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, field_validator

from app.agent.agent_checkpointer import SupabaseCheckpointer
from app.agent.builder import BuilderAgentGraph
from app.agent.env_vars import get_user_project_envs
from app.credits.credit_management import CreditManagement
from app.database.operations import DatabaseOperations
from app.database.schemas import MessageRole
from app.memory.code.chat_memory.chat_memory import get_chat_context_with_fallback
from app.services.mem0.mem0_memory import add_messages_memory
from app.services.supabase.supabase_management import SupabaseManagement
from app.util.logger import AppLogger
from app.util.types.api import ApiResponse

router = APIRouter()

REPO_URL_PREFIX = "https://github.com/"


class BuilderAgentRequest(BaseModel):
    user_id: uuid.UUID = Field(..., description="User ID")
    project_id: uuid.UUID = Field(..., description="Project ID")
    chat_session_id: uuid.UUID = Field(..., description="Chat session ID")
    message: str = Field(..., min_length=1, description="The query/message from the user")
    thread_id: Optional[str] = Field(
        None,
        description="Thread Id represents a single run of an agent graph flow"
    )
    resume_from_checkpoint: bool = Field(
        default=False,
        description="Whether this request should resume from an existing checkpoint",
    )
    use_planner: bool = Field(default=False, description="Whether the planner agent should be invoked")
    resume_node: str = Field(default=None, description="Name of agent node to continue from ")

    @field_validator("message")
    def validate_message(cls, v):
        """Validate that message is not empty"""
        if not v or v.strip() == "":
            raise ValueError("message cannot be empty or null")
        return v.strip()


class BuilderAgentResponse(BaseModel):
    content: str
    message_id: int
    created_at: str


@router.post("/", response_model=ApiResponse[BuilderAgentResponse])
async def builder_agent_generate(request: BuilderAgentRequest) -> ApiResponse[BuilderAgentResponse]:
    
    message, user_id = request.message, request.user_id
    chat_session_id = request.chat_session_id
    project_id = request.project_id
     
    project_data = await DatabaseOperations.get_project(str(project_id))
    if not project_data:
        #log.error(f"Project {project_id} not found", endpoint=request.endpoint, user_id=user_id)
        raise HTTPException(status_code=404, detail="Project not found")

    repo_url: str | None = project_data["repo_url"]
    
    if not repo_url:
        # log.error(
        #     "Project does not have a repo id",
        #     endpoint=request.endpoint,
        #     project_id=project_id,
        #     user_id=user_id,
        # )
        raise HTTPException(status_code=422, detail="Unable to proceed with this request. Please contact support")
    if not repo_url.startswith(REPO_URL_PREFIX):
        # log.error(
        #     "Project has an invalid repo url",
        #     endpoint=request.endpoint,
        #     project_id=project_id,
        #     user_id=user_id,
        #     repo_url=repo_url,
        # )
        raise HTTPException(status_code=422, detail="Unable to proceed with this request. Please contact support")

    # Ensure we always have a thread_id for checkpointing/tools
    thread_id = request.thread_id or str(uuid.uuid4())

    developer_agent = BuilderAgentGraph(
        user_id=str(user_id),
        project_id=str(project_id),
        repo_id=repo_url[len(REPO_URL_PREFIX):],
        chat_session_id=str(chat_session_id),
        thread_id=thread_id,
    )

    developer_agent_state = await developer_agent.ainvoke(message)
    response = getattr(
        developer_agent_state,
        "response",
        "Something went wrong. Unable to get the response from the agent.",
    )
    # Insert AI response into database
    await DatabaseOperations.insert_chat_message(
        chat_session_id=str(chat_session_id),
        content=message,
        role=MessageRole.USER,
    )
    
    insert_chat_res = await DatabaseOperations.insert_chat_message(
        chat_session_id=str(chat_session_id),
        content=response,
        role=MessageRole.AI,
    )

    return ApiResponse(success=True, data=BuilderAgentResponse(
        content=response,
        message_id=insert_chat_res["message_id"],
        created_at=insert_chat_res["created_at"],
    ))
    

async def stream_developer_agent(
    request: BuilderAgentRequest,
) -> AsyncGenerator[str, None]:
    """Generate streaming events from the developer agent"""
   
    user_id = str(request.user_id)
    project_id = str(request.project_id)
    chat_session_id = str(request.chat_session_id)
    # Ensure we always have a thread_id for checkpointing/tools
    local_thread_id = request.thread_id or str(uuid.uuid4())
 
    logger = AppLogger('api/builder-agent/stream', project_id, chat_session_id, local_thread_id)
    message = request.message
    
    project_data = DatabaseOperations.get_project(project_id)
    if not project_data:
        yield f"data: {json.dumps({'type': 'error', 'data': {'message': f'Project {project_id} not found'}})}"
        return
    
    repo_url: str | None = project_data.repo_url
     
    if not repo_url or not repo_url.startswith(REPO_URL_PREFIX):
        yield f"data: {json.dumps({'type': 'error', 'data': {'message': 'Invalid or missing repository URL'}})}"
        return
    
    env_vars: List[str] = get_user_project_envs(project_id, names_only=True)#DatabaseOperations.get_decrypted_secrets(project_id=project_id, decrypt=False)
    logger.info(func_name="", msg=f"Streaming for builder agent started", extra_tags=[f"Api-request"])
 
    #Check if user has sufficient credits
   
    #NOTE THIS ACTUALLY RETURTNS USAGE
    # llm = ChatOpenAI(
    #     model="anthropic/claude-3-opus",
    #     base_url="https://openrouter.ai/api/v1",
    #     api_key=os.environ.get("OPEN_ROUTER_API"),
    #     model_kwargs={
    #         "extra_body": {
    #             "usage": {"include": True}
    #         }
    #     }
    # )

    # response = llm.invoke("What is the capital of France?")
    # print("Response", response)
    # Create streaming developer agent
    
    try:
        if request.resume_from_checkpoint and request.thread_id:
            print(f"[builder_agent]: Triggering Langgraph flow from thread id: {request.thread_id}")
            logger.info(func_name="", msg=f"Triggering Langgraph flow from thread id: {request.thread_id}")
            
        developer_agent = BuilderAgentGraph(
            user_id=user_id,
            project_id=project_id,
            repo_id=int(project_data.repo_id),
            chat_session_id=chat_session_id,
            thread_id=local_thread_id,
            env_vars=env_vars,
            product_document=project_data.document_markdown,
            resume_node=request.resume_node,
            architecture_doc=project_data.architecture_doc,
            resume_from_checkpoint=bool(request.resume_from_checkpoint and request.thread_id),
        )

        # developer_agent = DeveloperAgentGraph(
        #     user_id=user_id,
        #     project_id=project_id,
        #     repo_id=int(project_data["repo_id"]),
        #     chat_session_id=chat_session_id,
        #     thread_id=local_thread_id,
        #     env_vars=env_vars,
        #     product_document=project_data["document_markdown"],
        #     resume_node=request.resume_node
        # )

        task = asyncio.create_task(
            developer_agent.ainvoke(
                message
            )
        )
        
        # Stream events from the developer agent, from LLM EVENT STREAMER Class
        async for data in developer_agent.get_streamer():
            # Forward each event to the client
            #print("Yielding:", data)
            yield data

        logger.info(func_name="stream_developer_agent", msg="🔥 Builder Agent Streaming complete")
        await task

    except Exception as e:
        logger.error(func_name="stream_developer_agent", msg=f"Developer agent error: {e}")
        yield f"data: {json.dumps({'type': 'error', 'data': {'message': f'Agent execution failed: {e!s}'}})}"


@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    """Stream builder agent responses in real-time"""


    # TODO Add a "lock" so that user's cant have multiple chats open at once.
    return StreamingResponse(
        stream_developer_agent(request),
        media_type="text/plain",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Content-Type-Options": "nosniff", 
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization",
            "X-Accel-Buffering": "no",  # Critical for nginx
        },
    )
