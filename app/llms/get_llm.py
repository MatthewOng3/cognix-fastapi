import os

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


def get_openrouter_llm(model: str, temperature=0.0, streaming=True, timeout=180.0):

    return ChatOpenAI(
        model=model,
        base_url="https://openrouter.ai/api/v1",
        temperature=temperature,
        api_key=os.environ.get("OPEN_ROUTER_API"),
        max_retries=3,
        timeout=timeout,
        streaming=streaming,
        extra_body={
            "usage": {"include": True}
        }
        # model_kwargs={
        #     "extra_body": {
        #         "usage": {"include": True}
        #     }
        # }
    )
