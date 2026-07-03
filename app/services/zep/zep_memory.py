from typing import List, Sequence
from langchain_core.messages import BaseMessage
from zep_cloud.types import Message
 
from app.services.zep.zep_service import get_zep_client
from app.services.zep.zep_user import get_memory_thread


async def add_messages_memory(user_id: str, chat_session_id: str, lc_messages: List[BaseMessage]):
    """
    @Description:
        Add messages of an interaction to user session memory. Zep recommends adding chat history for both AI and User in
        a single operation and order that mesages were created. 

    @Args:
         
    
    @Returns:
        Tuple of (success: bool, error_message: Optional[str])
    """
    client = get_zep_client()
    
    messages: Sequence[Message] = []
    
    #Transform LangChain messages into zep_cloud Message objects
    for lc_msg in lc_messages:
        # Determine role and role_type based on message type
        if hasattr(lc_msg, "type") and lc_msg.type == "ai":
            role = "assistant"
            role_type = "assistant"
        else:
            role = user_id
            role_type = "user"

        zep_message = Message(
            name=role,
            content=str(lc_msg.content),
            role=role_type,
        )
        
        messages.append(zep_message)

    #Add messages to memory
    res = client.thread.add_messages(thread_id=chat_session_id, messages=messages)
    
    return res

def safe_zep_get_chat_context(chat_session_id: str, user_id: str, summarise: bool = True) -> str:
    """
    :Description:
        Uses latest messages of a given conversation to search entire user graph and return results in form
        of a context block. The block provides a short summary of relevant context. 
        Context block acts as the the long term memory, if we want short term, we can get previous 4 messages or something. 

        Benefits:
        - Low token usage
        - Easier for LLMs to understand

        Trade-offs:
        - Higher latency
        - Some risk of missing important details
    :Args:
        Summarise -> Indicating if we want to retrieve full list memory or just the short summary of relevant context. Defaulted to True. 
    """
    zep = get_zep_client();

    
    #Get whole thread if it exists if not create one
    full_thread = get_memory_thread(user_id, chat_session_id)
    #print(f"[ZEP]:[safe_zep_get_chat_context] Retrieved full thread from zep for chat session id {chat_session_id}", full_thread)
    if summarise:
        try:
            memory_context = zep.thread.get_user_context(thread_id=chat_session_id, mode="summary").context;
            print("ZEP MEMORY RETRIEVED", memory_context, chat_session_id)
            return (memory_context or "") if memory_context else ""
        except Exception as e:
            print("ERROR RETRIEVING MEMORY ZEP:", e)
            return ""
    else:
        return full_thread

 
def safe_get_memory(session_id_input: str) -> str:
    zep = get_zep_client();

    try:
        memory_context = zep.memory.get(session_id=session_id_input)
        print("MEMORY RETRIEVED", memory_context )
        return (memory_context.summary.content or "") if memory_context and memory_context.summary else ""
    except Exception as e:
        print("ERROR RETRIEVING MEMORY:", e)
        return ""
