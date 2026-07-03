import asyncio
import json

from app.agent.developer import DeveloperAgentGraph
from app.util.llm_event_streamer import LlmEventStreamer

event_streamer = LlmEventStreamer()
TEST_USER_ID = "afcc6206-39b3-4642-b3aa-132aba505ad8"
TEST_PROJECT_ID = "eb580664-99dd-4d51-b037-8a904b6b7460"
TEST_REPO_ID = "Cognix-AI-Org/CapCut"

STREAM=False
message = 'Clicking "Render Video" does nothing, and the progress bar remains on 0%'


async def stream_agent(agent: DeveloperAgentGraph):
    task = asyncio.create_task(agent.astream(message))
    # Stream events from the developer agent
    async for event in event_streamer:
        # Forward each event to the client
        print(f"data: {json.dumps(event)}")

    await task

async def invoke_agent(agent: DeveloperAgentGraph):
    await agent.ainvoke(message)

if __name__ == "__main__":
    developer_agent = DeveloperAgentGraph(
        user_id=TEST_USER_ID,
        project_id=TEST_PROJECT_ID,
        repo_id=TEST_REPO_ID
    )
    if STREAM:
        response = asyncio.run(stream_agent(developer_agent))
    else:
        response = asyncio.run(invoke_agent(developer_agent))

    print(response)

