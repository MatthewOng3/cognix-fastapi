from typing import Any, Dict, Optional
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

from app.agent.constants import STYLE_PRESETS
from app.agent.utils import load_prompt
from app.llms.get_llm import get_openrouter_llm


class PlannerAgentTask(BaseModel):
    description: str
    task: str
    style_kit: str = None


class PlannerAgentResponse(BaseModel):
    tasks: list[PlannerAgentTask]


prompt_template = ChatPromptTemplate.from_messages([
    ("system", load_prompt("supervisor_planner/system_prompt.txt")),
    ("human", load_prompt("supervisor_planner/user_prompt.txt")),
])


class PlannerAgent:
    def __init__(self, model: str):
        self.model = model
        self.llm = get_openrouter_llm(model=self.model).with_structured_output(PlannerAgentResponse)

    def invoke(self, product_document) -> PlannerAgentResponse:
        response = self.llm.invoke(prompt_template.invoke({"product_document": product_document}).to_messages())
        return response

    async def ainvoke(self, product_document) -> PlannerAgentResponse:
        variables = {
            "product_document": product_document,
            "style_presets": STYLE_PRESETS
        }
        response = await self.llm.ainvoke(prompt_template.invoke(variables).to_messages())
        return response
