import os

from langchain.schema import AIMessage, HumanMessage, SystemMessage
from openai import OpenAI
from openai.types.chat import ChatCompletion

from app.agent.types import AgentMessage


def call_openrouter_llm(model: str, prompt: str, tools, messages: list[AgentMessage]) -> ChatCompletion:
    """ 
    :Description:
        Handles using open router to prompt LLMs 

    :Args:
        messages -> 
    """

    # Convert LangChain messages to OpenRouter format, might throw error as some models don't recognize langchain format
    openrouter_messages = [lc_message_to_openrouter(m) for m in messages]
    openai_client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ.get("OPEN_ROUTER_API"),
    )

    request_1 = {
        "model": model,
        "tools": tools,
        "messages": openrouter_messages,
    }

    data: ChatCompletion = openai_client.chat.completions.create(**request_1)
    
    # response = requests.post(
    #         url="https://openrouter.ai/api/v1/chat/completions",
    #         headers={
    #             "Authorization": f"Bearer {os.environ.get('OPEN_ROUTER_API')}",
    #             "Content-Type": "application/json"
    #             #"HTTP-Referer": "<YOUR_SITE_URL>", # Optional. Site URL for rankings on openrouter.ai.
    #             #"X-Title": "<YOUR_SITE_NAME>", # Optional. Site title for rankings on openrouter.ai.
    #         },
    #         data=json.dumps(
    #             {
    #             "model": model,
    #             "messages": openrouter_messages,
    #             "tools": tools
    #             }
    #         )
    #     )
    
    # data = response.json()
    print("OPEN ROUTER LLM JSON RESPONSE", data)

    return data
    # return OpenRouterResponse(
    #     id=data.id,
    #     choices=data.choices,
    #     created=data['created'],
    #     model=data['model'],
    #     object=data['object'],
    #     system_fingerprint=data.get('system_fingerprint'),
    #     usage=data.get('usage')
    # )

  # Type checkers will expect this to match OpenRouterResponse

def get_message_content(msg) -> str:
    if isinstance(msg, str):
        return msg
    # If it has a 'content' attribute, return it
    if hasattr(msg, "content"):
        return msg.content
    # Fallback: convert to string
    return str(msg)

def lc_message_to_openrouter(msg):
    if isinstance(msg, HumanMessage):
        role = "user"
    elif isinstance(msg, AIMessage):
        role = "assistant"
    elif isinstance(msg, SystemMessage):
        role = "system"
    else:
        raise ValueError(f"Unknown message type: {type(msg)}")
    return {"role": role, "content": msg.content}

