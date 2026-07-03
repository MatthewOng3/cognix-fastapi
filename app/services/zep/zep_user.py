
from zep_cloud.errors.not_found_error import NotFoundError
from zep_cloud.types import MessageListResponse

from app.models.user import UserProjectData
from app.services.zep.zep_service import get_zep_client


def get_user(user_id: str, chat_session_id: str) -> str:
    """
    :Description:
        Get a user or if no user retrieved we create one.

    :Args:
    ----
        
    
    :Returns:
    ----
        User zep object. 

    """
    client = get_zep_client()

    try:
        user = client.user.get(user_id=user_id)
    except Exception as e:
        print(e)
        # Create a new user, docs say they prefer first name and last name to associate references in conversations to user better.
        user = client.user.add(
            user_id=user_id,
            #email=request.email, #Email is recommended to better identify the user
        )

    return user
        


def get_memory_thread(user_id: str, chat_session_id: str) -> MessageListResponse:
    """
    :Description:
        Get user session using chat session id from DB or create user if session does not exist. 
        Thread represents a specific conversation and we can use our own chat session id for thread id. 

    :Return:
        Thread history of a converssation
    """
    zep = get_zep_client();

    #Get user or ensure its created
    #Not sure if most efficient to check each time but should be fine for now
    get_user(user_id, chat_session_id=chat_session_id)
    
    try:
        thread = zep.thread.get(chat_session_id)
    except Exception as e:
        print(f"ZEP THREAD NOT FOUND for user id: {user_id}, and session id: {chat_session_id}", e)
        thread = None
    
    
    #It seems if no thread exists total_count would just be 0 and return and empty array
    if thread and thread.total_count > 0:
        return thread

    #If no thread exists we create a new one
    res = zep.thread.create(
        thread_id=chat_session_id,
        user_id=user_id,
    )

    print(f"ZEP CREATED THREAD for chat session id: {chat_session_id}", res)

    # Now fetch the session again, do this so it won't get typed as none
    thread = zep.thread.get(chat_session_id)

    print(f"[ZEP]:[get_memory_thread] Retrieved thread for chat session id: {chat_session_id}", thread)
    return thread
