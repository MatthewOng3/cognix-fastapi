from app.agent.builder.config import REASONING_LLM_MODEL
from app.agent.supervisor_planner.agent import PlannerAgentTask, PlannerAgent

def create_planner_agent():
    return PlannerAgent(
        model=REASONING_LLM_MODEL,
    )
