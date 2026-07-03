from langchain.schema import BaseMessage, SystemMessage
from langchain_core.language_models import LanguageModelInput
from langchain_core.runnables import Runnable
from langchain_core.tools import tool
from langchain_core.messages import ToolMessage
from typing import Annotated, Callable, List, Dict, Sequence
from langchain_core.messages import ToolMessage
from langgraph.graph import add_messages


@tool
def generate_doc(convo: Annotated[Sequence[BaseMessage], add_messages], llm: Runnable[LanguageModelInput, BaseMessage]):
    """
    Use this tool to understand the product vision of the user so far and to generate the markdown 
    format of the product requirements document.
    This tool should only return the markdown version of the generated document and nothing else. 
    """
    print("IN GENERATE DOC TOOL", convo)
    
    #TODO Grab memory of entire conversation in state or with zep

    #TODO prompt another LLM to generate the pure markdown and return that 
    response = llm.invoke([
        SystemMessage(content=self.prompt)
    ]) #Needs its own prompt

    print("GENERATE DOC RESPOSNE", response )
    return response

# Define a registry type for clarity
ToolRegistry = Dict[str, Callable]

def build_tool_registry(tools: List[Callable]) -> ToolRegistry:
    """
    Creates a mapping from tool name to callable function associated with that tool
    """
    return {tool.name: tool.func for tool in tools}


def execute_tool(tool_call, name2tool: ToolRegistry, state, llm: Runnable[LanguageModelInput, BaseMessage]) -> ToolMessage:
    tool_id = tool_call["id"]
    tool_name = tool_call["name"]
    tool_args = tool_call["args"]

    print(f"[Tool Call] {tool_id}: {tool_name}({tool_args})")

    if tool_name not in name2tool:
        raise ValueError(f"Tool '{tool_name}' not found in registry.")

    tool_out = name2tool[tool_name](**tool_args, state=state, llm=llm)
    return ToolMessage(content=str(tool_out), tool_call_id=tool_id)
