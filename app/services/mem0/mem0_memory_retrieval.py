from typing import List, Optional
from langchain.schema import AIMessage, BaseMessage, HumanMessage
from app.agent.types import AgentID
from app.services.mem0.mem0_client import get_mem0_client
from app.services.mem0.mem0_types import Mem0Memory
 
def get_session_memories(
    chat_session_id: str,
    user_id: str,
    agent_ids: Optional[List[AgentID]] = None,
    include_user: bool = True,
    sort_by_date: bool = True
) -> List[BaseMessage]:
    """
    Retrieve all memories for a chat session with flexible filtering.
    
    :Args:
        chat_session_id: The chat session identifier
        user_id: The user identifier
        agent_ids: Optional list of specific agent IDs to include. If None, includes all agents. If we want no agents, put [].
        include_user: Whether to include user memories (default: True)
        sort_by_date: Whether to sort results by creation date (default: True)
    
    :Returns:
        List of BaseMessage objects (HumanMessage or AIMessage)
    
    :Examples:
        # Case 1: All agents and user
        get_session_memories(session_id, user_id)
        
        # Case 2: Specific agents and user
        get_session_memories(session_id, user_id, agent_ids=["product_agent", "developer_frontend"])
        
        # Case 3: User only
        get_session_memories(session_id, user_id, agent_ids=[], include_user=True)
        
        # Case 4: Specific agents only (no user)
        get_session_memories(session_id, user_id, agent_ids=["product_agent"], include_user=False)
    """
    client = get_mem0_client()
    
    try:
        # Build filter based on requirements
        or_conditions = []
        
        # Add user condition if requested
        if include_user:
            or_conditions.append({"user_id": user_id})
        
        # Add agent conditions
        if agent_ids is None:
            # Include all agents
            or_conditions.append({"agent_id": "*"})
        elif len(agent_ids) > 0:
            # Include specific agents
            for agent_id in agent_ids:
                or_conditions.append({"agent_id": agent_id})
        
        # Construct final filter
        if len(or_conditions) == 0:
            raise ValueError("Must include at least user memories or agent memories")
        
        filter_query = {
            "AND": [
                {"run_id": chat_session_id},
                {"OR": or_conditions} if len(or_conditions) > 1 else or_conditions[0]
            ]
        }
        
        print(f"[get_session_memories]: Retrieving memories with filter: {filter_query}")
        
        memories: List[Mem0Memory] = client.get_all(filters=filter_query)
        
        # Sort by creation date if requested
        if sort_by_date and memories:
            memories = sorted(memories, key=lambda m: m.get("created_at", ""))
        
        print(f"[get_session_memories]: Retrieved memories: {memories}")
        
        return convert_mem0_memory(memories)
        
    except Exception as e:
        print(f"ERROR RETRIEVING SESSION MEMORIES: {e}")
        raise e


def search_project_memories(
    query: str,
    project_id: str,
    user_id: str,
    agent_ids: List[AgentID] = None,
    chat_session_ids: Optional[List[str]] = None,  # NEW
    include_user: bool = True,
    limit: Optional[int] = None
) -> List[BaseMessage]:
    """
    Search memories across multiple chat sessions within a project.
    
    :Args:
        query: Search query string
        project_id: The project identifier
        user_id: The user identifier
        agent_ids: Optional list of agent IDs to search
        chat_session_ids: Optional list of session IDs to search within
        include_user: Whether to include user memories
        limit: Optional limit per search call
    
    :Returns:
        List of relevant BaseMessage objects from across sessions
    
    :Examples:
        # Search all project memories
        search_project_memories("authentication requirements", "project_123", "user_456")
        
        # Search only product agent from planner session (while in builder)
        search_project_memories("user requirements", "project_123", "user_456",
                               agent_ids=["product_agent"],
                               chat_session_ids=["planner_session"],
                               include_user=False)
    """
    client = get_mem0_client()
    all_results: List[Mem0Memory] = []
    
    try:
        # Build metadata filter
        metadata_filter = {"project_id": project_id}
        
        # If specific sessions requested, we need to handle this differently
        # Mem0's search might not support run_id filtering directly with metadata
        # So we'll filter results after retrieval
        
        if include_user:
            print(f"[search_project_memories]: Searching user memories")
            user_results = client.search(
                query=query,
                user_id=user_id,
                metadata=metadata_filter,
                limit=limit
            )
            all_results.extend(user_results)
        
        # Search specified agents (now always explicit)
        for agent_id in agent_ids:
            print(f"[search_project_memories]: Searching agent '{agent_id}'")
            agent_results = client.search(
                query=query,
                agent_id=agent_id,
                metadata=metadata_filter,
                limit=limit
            )
            all_results.extend(agent_results)
        
        # Filter by session IDs if specified
        if chat_session_ids is not None and len(chat_session_ids) > 0:
            session_set = set(chat_session_ids)
            all_results = [
                mem for mem in all_results 
                if mem.get("metadata", {}).get("chat_session_id") in session_set
            ]
            print(f"[search_project_memories]: Filtered to sessions: {chat_session_ids}")
        
        # Deduplicate
        seen_ids = set()
        unique_results = []
        for mem in all_results:
            if mem["id"] not in seen_ids:
                seen_ids.add(mem["id"])
                unique_results.append(mem)
        
        print(f"[search_project_memories]: Found {len(unique_results)} unique results")
        
        return convert_mem0_memory(unique_results)
        
    except Exception as e:
        print(f"ERROR SEARCHING PROJECT MEMORIES: {e}")
        raise e


def get_user_only_memories(
    chat_session_id: str,
    user_id: str,
    sort_by_date: bool = True
) -> List[BaseMessage]:
    """
    Retrieve only user memories for a chat session.
    Convenience function for common use case.
    
    :Args:
        chat_session_id: The chat session identifier
        user_id: The user identifier
        sort_by_date: Whether to sort by creation date
    
    :Returns:
        List of HumanMessage objects
    """
    return get_session_memories(
        chat_session_id=chat_session_id,
        user_id=user_id,
        agent_ids=[],  # Empty list = no agents
        include_user=True,
        sort_by_date=sort_by_date
    )


def get_agent_only_memories(
    chat_session_id: str,
    user_id: str,
    agent_ids: List[AgentID],
    sort_by_date: bool = True
) -> List[BaseMessage]:
    """
    Retrieve only specific agent memories for a chat session (no user memories).
    Convenience function for Case 4.
    
    :Args:
        chat_session_id: The chat session identifier
        user_id: The user identifier (needed for context but won't be included in results)
        agent_ids: List of specific agent IDs to retrieve
        sort_by_date: Whether to sort by creation date
    
    :Returns:
        List of AIMessage objects from specified agents
    """
    return get_session_memories(
        chat_session_id=chat_session_id,
        user_id=user_id,
        agent_ids=agent_ids,
        include_user=False,  # Exclude user memories
        sort_by_date=sort_by_date
    )


def convert_mem0_memory(mem0_memory: List[Mem0Memory]) -> List[BaseMessage]:
    """
    Convert Mem0Memory objects to LangChain BaseMessage objects.
    
    :Args:
        mem0_memory: List of Mem0Memory dictionaries
    
    :Returns:
        List of BaseMessage objects (HumanMessage or AIMessage)
    """
    messages = []
    for mem in mem0_memory:
        # Determine role based on which ID is present
        role = "user" if mem.get("user_id") is not None else "assistant"
        content = mem.get("memory") or ""
        
        if not content:
            continue  # Skip empty memories
        
        if role == "assistant":
            messages.append(AIMessage(content=content))
        else:
            messages.append(HumanMessage(content=content))
    
    return messages