import asyncio
from typing import Any, Dict, List, Literal, Optional, Sequence, TypedDict
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel
 
from app.agent.types import AgentID
from app.services.mem0.mem0_client import get_mem0_client
from app.services.mem0.mem0_memory_retrieval import get_session_memories

class Mem0Message(BaseModel):
    content: str
    role: str

class Mem0Memory(TypedDict):
    id: str
    memory: str
    user_id: str
    metadata: Optional[Dict[str, Any]]  # can be None
    categories: List[str]
    created_at: str
    updated_at: str
    expiration_date: str


async def add_messages_memory(chat_session_id: str, thread_id: str, lc_messages: List[BaseMessage], user_id: str | None = None, agent_id: Optional[AgentID] = None):
    """
    :Description:
        Add messages to be processed by mem0 memory. It seems based on role, user id gets assigned to user messages and agent_id gets assigned to
        asssistant messages only, not both, run_id and metadata gets assigned to all memories. So currently using chat_session_id for run_id. 

        Adding messages memory happens after each agent run , adding memory for specific agents.
    :Args:
         
    
    :Returns:
        Tuple of (success: bool, error_message: Optional[str])
    """
    client = get_mem0_client()
    
    messages: Sequence[Dict[str, Any]] = []
    
    #Transform LangChain messages into mem0 Message objects
    for lc_msg in lc_messages:
        # Determine role and role_type based on message type
        if hasattr(lc_msg, "type") and lc_msg.type == "ai":
            role_type = "assistant"
        else:
            role_type = "user"

        mem0_message = Mem0Message(
            content=str(lc_msg.content),
            role=role_type
        )
        
        messages.append(mem0_message.model_dump())

    print("[add_messages_memory]: Add messages ", messages)

    #Add messages to memory
    try:
        res = await client.add(
            messages=messages,
            user_id=user_id,
            agent_id=agent_id,
            #session_id=chat_session_id,
            run_id=chat_session_id,
            metadata={"chat_session_id": chat_session_id, "thread_id": thread_id},
        )

        return res

    except Exception as e:
        print("Mem0 ADD ERROR:", e)
        return None

    # res = await asyncio.to_thread(
    #     client.add,
    #     messages=messages,
    #     user_id=user_id,
    #     agent_id=agent_type,
    #     session_id=chat_session_id,
    #     run_id=chat_session_id,
    #     metadata={"chat_session_id": chat_session_id},
    # )

def safe_mem0_get_chat_context(chat_session_id: str, user_id: str, user_prompt: str, agent_id:  Optional[AgentID] = None, summarise: bool = True) -> List[BaseMessage]:
    """
    :Description:
        Mem0 is dumb as their search function works as a stacking filter, meaning if I specify agent id and user id, I will get nothing because memories arent saved with both
        of those information I believe. 
        Retrieves memories either semantically or all, across the entire chat session id

    :Args:
         
    """
    if not summarise:
        #Default is retrieve all memories for a session
        try:
            memories = get_session_memories(chat_session_id, user_id)
            return memories
        except Exception as e:
            raise Exception("Error retrieving all memories for a session, using mem0 filters", e)
    else:
        try:
            memories = search_session_memories(user_prompt, chat_session_id, user_id)
           
            return 
        except Exception as e:
            print("ERROR RETRIEVING MEMORY MEM0:", e)
            return ""


def convert_mem0_memory(mem0_memory: List[Mem0Memory]) -> List[BaseMessage]:
    #print("[safe_mem0_get_chat_context]: Mem0 Search Summarized Memory Results", combined)
    messages = []
    for mem in mem0_memory:
        role = "user" if mem.get("user_id") is not None else "assistant"
        content = mem.get("memory") or ""
        if role == "assistant":
            messages.append(AIMessage(content))
        else:
            messages.append(HumanMessage(content))
    
    return messages