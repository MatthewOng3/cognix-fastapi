
from typing import List
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from app.database.operations import DatabaseOperations
import logging

from app.services.mem0.mem0_memory import safe_mem0_get_chat_context
from app.services.zep.zep_memory import safe_zep_get_chat_context

# Configure logging
logging.basicConfig(
    level=logging.INFO,  # Show INFO, WARNING, ERROR, CRITICAL
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)


def get_chat_context_with_fallback(
    chat_session_id: str, 
    user_id: str, 
    user_prompt: str,
    project_id: str = None,
    summarise: bool = True,
    max_retries: int = 2,
    timeout_seconds: int = 60
) -> List[BaseMessage]:
    """
    Robust wrapper for getting chat context with multiple fallback mechanisms.
    
    :Description:
        Attempts to get chat context using the primary method (safe_get_chat_context),
        with multiple fallback strategies if the primary method fails.
        
    :Fallback Strategy:
        1. Primary: safe_get_chat_context with Zep/Mem0
        2. Fallback 1: Retry primary method (network issues)
        3. Fallback 2: Try without summarization
        4. Fallback 3: Get basic conversation history from database
        
    :Args:
        chat_session_id: The chat session identifier
        user_id: The user identifier
        summarise: Whether to return summarized context (default: True)
        max_retries: Maximum retry attempts for primary method (default: 2)
        timeout_seconds: Timeout for primary method calls (default: 10)
        
    :Returns:
        str: Chat context string, empty string if all methods fail
        List of base message langchain types.
    """
    
    #Only bother using mem0 for semantic searching, else use supabase chat history
    if summarise:
        try:
            # Primary method: Try user context function from Zep. 
            #logger.info(f"Attempting zep get chat context method for chat_session_id: {chat_session_id}")
            
            logger.info(f"Attempting mem0 get chat context method for chat_session_id: {chat_session_id}")
            context = safe_mem0_get_chat_context(chat_session_id=chat_session_id, user_id=user_id, user_prompt=user_prompt, summarise=summarise) #safe_zep_get_chat_context(chat_session_id, user_id, summarise)
            
            if context:
                logger.info(f"Primary method succeeded for {chat_session_id}")
                return context
        
        except Exception as e:
            logger.warning(f"Primary method failed for {chat_session_id}: {str(e)}")
    
    # try:
    #     # Fallback 1: Try opposite summarization setting from Zep
    #     logger.info(f"Attempting zep non summarized for {chat_session_id}")
    #     context = safe_zep_get_chat_context(chat_session_id, user_id, not summarise)
    #     if context:
    #         logger.info(f"Fallback 1 succeeded for {chat_session_id}")
    #         return context
    
    # except Exception as e:
    #     logger.warning(f"Fallback 1 failed for {chat_session_id}: {str(e)}")
    
    try:
        # Fallback 2: Get recent messages from our supabase
        logger.info(f"Attempting fallback 2 (database messages) for {chat_session_id}")
        context = get_recent_messages_from_db(chat_session_id, user_id, limit=10)
        if context:
            logger.info(f"Fallback 2 succeeded for {chat_session_id}")
            return context
            
    except Exception as e:
        logger.warning(f"Fallback 2 failed for {chat_session_id}: {str(e)}")
    
    return []

def get_recent_messages_from_db(chat_session_id: str, user_id: str, limit: int = 10) -> List[BaseMessage]:
    """
    Get chat history messages directly from database. Generally used when zep/mem0 fails, or to get
    raw chat history. 
    
    :Args:
        chat_session_id: The chat session identifier
        user_id: The user identifier  
        limit: Maximum number of recent messages to retrieve
    
    :Returns:
        List[BaseMessage] : List of lanchain base message type with roles
    """
    try:
 
        messages = DatabaseOperations.get_chat_history(session_id=chat_session_id, limit=limit)
        lc_messages: List[BaseMessage] = []

        if not messages:
            return []
        
        # Sort or reverse messages to chronological order if needed
        for message in messages:
            role = message.get("role", "user")
            content = message.get("content", "")

            # Convert to LangChain message
            if role.lower() in ["AI", "assistant"]:
                lc_messages.append(AIMessage(content))
            else:
                lc_messages.append(HumanMessage(content))
 
        return lc_messages
        
    except Exception as e:
        logger.error(f"Database fallback failed for {chat_session_id}: {str(e)}")
        raise
