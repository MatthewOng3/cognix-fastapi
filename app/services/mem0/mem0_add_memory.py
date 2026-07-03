from typing import List
from langchain_core.messages import BaseMessage

from app.agent.types import AgentID
from app.services.mem0.mem0_client import get_mem0_client
from app.services.mem0.mem0_memory import Mem0Message 

def add_user_messages_memory(
    user_id: str,
    project_id: str,
    chat_session_id: str, 
    thread_id: str, 
    lc_messages: List[BaseMessage]
):
    """
    Add user messages to mem0 memory.
    
    :Args:
        user_id: The user identifier
        chat_session_id: The chat session identifier (used as run_id)
        thread_id: The thread identifier
        lc_messages: List of user messages (HumanMessage types)
    
    :Returns:
        Response from mem0 or None on error
    """
    client = get_mem0_client()
    
    messages = []
    for lc_msg in lc_messages:
        mem0_message = Mem0Message(
            content=str(lc_msg.content),
            role="user"
        )
        messages.append(mem0_message.model_dump())
    
    print(f"[add_user_messages_memory]: Adding {len(messages)} user messages")
    
    try:
        res = client.add(
            messages=messages,
            user_id=user_id,
            agent_id=None,
            run_id=chat_session_id,
            metadata={
                "project_id": project_id,
                "chat_session_id": chat_session_id, 
                "thread_id": thread_id
            },
        )
        return res
    except Exception as e:
        print(f"Mem0 ADD USER ERROR: {e}")
        return None


def add_agent_messages_memory(
    agent_id: AgentID,
    user_id: str,
    project_id: str,
    chat_session_id: str,
    thread_id: str,
    lc_messages: List[BaseMessage]
):
    """
    Add agent response messages to mem0 memory.
    
    :Args:
        agent_id: The agent identifier (product_agent, supervisor_research, etc.)
        user_id: The user identifier (for context)
        chat_session_id: The chat session identifier (used as run_id)
        thread_id: The thread identifier
        lc_messages: List of agent messages (AIMessage types)
    
    :Returns:
        Response from mem0 or None on error
    """
    client = get_mem0_client()
    
    messages = []
    for lc_msg in lc_messages:
        mem0_message = Mem0Message(
            content=str(lc_msg.content),
            role="assistant"
        )
        messages.append(mem0_message.model_dump())
    
    print(f"[add_agent_messages_memory]: Adding {len(messages)} messages for agent '{agent_id}'")
    
    try:
        res = client.add(
            messages=messages,
            user_id=None,  # Agent messages don't have user_id
            agent_id=agent_id,
            run_id=chat_session_id,
            metadata={
                "project_id": project_id,
                "chat_session_id": chat_session_id,
                "thread_id": thread_id,
                "agent_id": agent_id  # Duplicate for easier filtering
            },
        )
        return res
    except Exception as e:
        print(f"Mem0 ADD AGENT ERROR for {agent_id}: {e}")
        raise e