from asyncio import current_task
from enum import Enum
from typing import List, Literal

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel

from app.agent.agent_checkpointer import SupabaseCheckpointer
from app.agent.builder.config import CODING_LLM_MODEL, REASONING_LLM_MODEL
from app.agent.developer.supervisor.agent import (
    DeveloperSupervisorAgent,
)
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import create_commit_message
from app.agent.env_vars import get_user_project_envs
from app.config import settings
from app.credits.credit_management import CreditManagement
from app.database.operations import DatabaseOperations
from app.database.schemas import MessageRole, ProjectIntegrationSchema
from app.services.github.repo_manager import RepoManager
# from app.services.zep.zep_memory import add_messages_memory
from app.services.mem0.mem0_memory import add_messages_memory
from app.util.function.deployment import trigger_deployment
from app.util.llm_event_streamer import LlmEventStreamer, StreamEvent
import os
from jinja2 import Environment, FileSystemLoader

from app.util.logger import AppLogger


 
class DeveloperAgentStage(Enum):
    CODING = "coding"
    BUILDING = "building"
    DEPLOYING = "deploying"
    CLEAN_UP = "clean_up"


class AgentState(BaseModel):
    original_query: str
    current_prompt: str
    build_attempts: int

    response: str | None

    ## Fields related to Supervisor agent
    supervisor_messages: list[str]

    current_stage: str
    integration_required: bool


BUILD_DOCKER_FLAKY_ERROR_MSG = "Could not read package.json: Error: ENOENT: no such file or directory, open '/package.json'"

MAX_ITERATIONS = 3
MAX_BUILD_ATTEMPTS = 5

SUPERVISOR_NODE = "supervisor"
INTEGRATION_NODE = "integration"
BUILD_NODE = "code_compile"
MEMORY_NODE = "memory"
TEMPLATE_NODE = "template"
DEPLOY_NODE = "deploy"
FINISH_NODE = "finish"


def get_initial_state(query) -> AgentState:
    return AgentState(
        original_query=query,
        current_prompt=query,
        build_attempts=0,
        response= None,
        supervisor_messages=[],
        current_stage="",
        integration_required=False
    )


class DeveloperAgentGraph:
    def __init__(self, user_id: str, project_id: str, repo_id: int, chat_session_id: str, thread_id: str, env_vars: List[str] = [], product_document: str | None = None, resume_node: str | None = None):
        self.user_id = user_id
        self.project_id = project_id
        self.repo_id = repo_id
        self.chat_session_id = chat_session_id
        self.product_document = product_document
        self.thread_id = thread_id
        self.check_pointer = SupabaseCheckpointer(resume_node=resume_node)
        self.streamer = LlmEventStreamer()
        self.commit_sha = None
        self.credit_manager = CreditManagement(user_id)

        tool_runtime_args: ToolRuntimeArgs = {
            "project_id": project_id,
            "user_id": user_id,
            "repo_id": repo_id,
            "chat_session_id": chat_session_id,
            "repo_manager": RepoManager(project_id=project_id, user_id=user_id, repo_id=repo_id, chat_session_id=chat_session_id, thread_id=thread_id),
            "streamer": self.streamer,
            "thread_id": thread_id,
            "env_vars": env_vars
        }

        self.tool_runtime_args = tool_runtime_args

        self.graph = self._build_graph()
        self.supervisor_agent = DeveloperSupervisorAgent(
            model=REASONING_LLM_MODEL,
            tool_runtime_args=self.tool_runtime_args,
            product_document=self.product_document,
        )

        if self.product_document:
            print(f"[DEVELOPER_SUPERVISOR] Using product document of length {len(self.product_document)}")
        else:
            print("[DEVELOPER_SUPERVISOR] No product document found.")
        self.logger = AppLogger("app/agent/developer/__init__", project_id, chat_session_id, thread_id)
 

    def _build_graph(self):
        agent_graph = StateGraph(AgentState)
        agent_graph.add_node(SUPERVISOR_NODE, self.supervisor)
        agent_graph.add_node(INTEGRATION_NODE, self.integration_check)
        agent_graph.add_node(DEPLOY_NODE, self.deploy)
        agent_graph.add_node(BUILD_NODE, self.code_compiler)
        agent_graph.add_node(TEMPLATE_NODE, self.render_workflow_templates)
        agent_graph.add_node(MEMORY_NODE, self.update_memory)
        agent_graph.add_node(FINISH_NODE, self.finish_up)

        #agent_graph.add_edge(START, TEMPLATE_NODE)
        agent_graph.add_edge(START, SUPERVISOR_NODE)
        agent_graph.add_conditional_edges(
            SUPERVISOR_NODE,
            self._route_after_supervisor,
            {
                "skip": MEMORY_NODE,
                "continue": INTEGRATION_NODE,
            },
        )
        agent_graph.add_conditional_edges(
            INTEGRATION_NODE,
            self._should_finish_after_integration,
            {
                "finish": FINISH_NODE,
                "continue": TEMPLATE_NODE,
                "skip": MEMORY_NODE,
            },
        )
        agent_graph.add_edge(TEMPLATE_NODE, BUILD_NODE)
        agent_graph.add_edge(DEPLOY_NODE, MEMORY_NODE)
        agent_graph.add_edge(MEMORY_NODE, FINISH_NODE)
        agent_graph.add_edge(FINISH_NODE, END)
        return agent_graph.compile(checkpointer=self.check_pointer)
 

    def emit_event(self, event: StreamEvent):
        if self.streamer is None:
            return
        self.streamer.emit_event(event)

    def _route_after_supervisor(self, state: AgentState) -> str:
        """Determine whether to skip directly to finish after supervisor."""
        # integration = DatabaseOperations.get_pending_integration(self.tool_runtime_args["project_id"])
        # if integration:
        #     return "continue"
        if self.supervisor_agent.requires_build_pipeline:
            return "continue"
        return "skip"

    def _should_finish_after_integration(self, state: AgentState) -> str:
        """Determine if we should finish after integration check or continue to template"""
        #integration = DatabaseOperations.get_pending_integration(self.tool_runtime_args["project_id"])
        return "skip" if state.integration_required else "continue"

    # https://langchain-ai.github.io/langgraph/tutorials/multi_agent/agent_supervisor/
    async def supervisor(self, state: AgentState) -> AgentState:
        self.logger.info(func_name="supervisor", msg=f"[SUPERVISOR_NODE]: Started supervisor agent node")
        state.current_stage = SUPERVISOR_NODE

        # Emit thinking status  
        self.emit_event(StreamEvent(
            type="status_update",
            data={"status": "thinking"},
        ))
        
        self.logger.info(func_name="supervisor", msg=f"Current prompt {state.current_prompt}")
        response = await self.supervisor_agent.ainvoke(state.current_prompt)
        
        message = getattr(response, "final_message", "Unable to get message from Cognix")
        state.supervisor_messages.append(message)
        return state

    async def integration_check(self, state: AgentState) -> AgentState:
        """
        :Description:
            Integration node checks if project has any pending integrations to be
            executed, if so we go straight to finish and let user finish up integration before
            continuing the build and deploy process, using checkpointing to save state. 

        """
        self.logger.info(func_name="integration_check", msg=f"[INTEGRATION_NODE]: Started integration check function")
        state.current_stage = INTEGRATION_NODE
        integration =  DatabaseOperations.get_pending_integration(self.tool_runtime_args["project_id"])
        
        if integration:
            
            integration_payload = {
                "serviceName": integration["integration_name"],
                "projectId":  integration["project_id"],
                "status": integration["status"],
                "threadId": self.tool_runtime_args["thread_id"],
                "chatSessionId": self.tool_runtime_args["chat_session_id"],
                "created_at": integration["created_at"],
                "currentStep": 0
            }
            #Content component that nextjs will interpret and render appropriately 
            content_component = {"type": "integration", "props": integration_payload}
 
            self.emit_event(StreamEvent(
                type="integration_required",
                data= integration_payload,
            ))
            # Update state to indicate integration is required
            state.integration_required = True

            #Insert chat history pre emptively for integration message
            await DatabaseOperations.insert_chat_message(
                chat_session_id=self.tool_runtime_args["chat_session_id"],
                role=MessageRole.AI,
                message_component=content_component
            )
             
            self.logger.info(func_name="integration_check",  msg=f"Pending integration sent to frontend: {integration}")

        return state

    async def render_workflow_templates(self, state: AgentState) -> AgentState:
        """
        :Description:
            Render the deploy-preview action template and dockerfile tempalte using Jinja inside the user's repo.
            This dynamically fills in build_args before committing at the moment nothing else. Overwrites the previous
            dokku github action yaml file and Dockerfile. 

            Currently use it to:
            1. Dynamically render NextJS Url for github action so we can receive action completion updates.
            2. Add ENV and ARGs dynamically to Dockerfile 

        """
        self.logger.info(func_name="render_workflow_templates", msg=f"[TEMPLATE_NODE]: Started node function to jinja render templates")
        state.current_stage = TEMPLATE_NODE
        repo_path = self.tool_runtime_args["repo_manager"].local_path

        # Absolute path to template directory
        template_dir = os.path.join(os.path.dirname(__file__), "..", "..", "services", "dokku")
        template_dir = os.path.abspath(template_dir)

        env = Environment(
            loader=FileSystemLoader(template_dir),
            block_start_string="[%", block_end_string="%]",
            variable_start_string="[[", variable_end_string="]]",
        )

        # Load the dokku template by its filename
        dokku_template = env.get_template("deploy-preview-template.yml.j2")
        docker_template = env.get_template("dockerfile.j2")
        
        # Here you can dynamically determine which secrets are needed.
        # For example, you could fetch from repo config or hardcode defaults
        #build_args = self.tool_runtime_args["repo_manager"].get_repo_secret_names()#FETCH SECRETS FROM REPO ["NEXT_PUBLIC_API_URL", "SENTRY_AUTH_TOKEN", "NEW_SECRET_KEY"]
        
        build_args = get_user_project_envs(project_id=self.tool_runtime_args["project_id"], names_only=True)
        
        #Dokku build args
        #Mainly for Github action to request to and they cant request local host route so need to expost port
        cognix_url =  settings.COGNIX_BASE_URL
        
        dokku_build_args = {"NEXT_API_URL": cognix_url}
        dokku_rendered_workflow = dokku_template.render(**dokku_build_args)
        docker_rendered = docker_template.render(build_args=build_args)
        
        dokku_output_path = os.path.join(repo_path, ".github", "workflows", "deploy-preview.yaml")
        docker_output_path = os.path.join(repo_path, "Dockerfile")
        
        
        os.makedirs(os.path.dirname(dokku_output_path), exist_ok=True)
        with open(dokku_output_path, "w") as f:
            f.write(dokku_rendered_workflow)

        with open(docker_output_path, "w") as f:
            f.write(docker_rendered)

        self.logger.info(func_name="render_workflow_templates", msg=f"✅ Rendered workflow template with build args: {build_args}")
        return state
        

    async def code_compiler(self, state: AgentState) -> Command:
        """This node checks if the project can still successfully compile"""
        self.logger.info(func_name="coder_compiler", msg=f"[BUILD_NODE] Started build node process")
        state.current_stage = BUILD_NODE
        repo_manager = self.tool_runtime_args["repo_manager"]

        # Check for changes first
        if not repo_manager.has_changes():
            self.logger.info(func_name="code_compiler",  msg=f"Skipping build node as no changes")
            return Command(goto=DEPLOY_NODE)

        self.streamer.emit_stream_event("status_update", {"status": "building"})
        self.emit_event(StreamEvent(
            type="build_start",
            data={"message": "Starting build process"},
        ))
        self.logger.info(func_name="code_compiler",  msg=f"Build Attempt: {state.build_attempts}")

        # Create commit message
        commit_message = create_commit_message(state.supervisor_messages, state.original_query)
        
        #secrets = DatabaseOperations.get_decrypted_secrets(self.project_id)
        # Convert list of dicts into build args dict
        #buildargs = {s["secret_name"]: s["secret_value"] for s in secrets}
        buildargs = get_user_project_envs(project_id=self.tool_runtime_args["project_id"])

        self.logger.info(func_name="code_compiler",  msg=f"Build Args Retrieved")

        #======== Get Project Docker image =======
        try:
            docker_image = repo_manager.get_docker_image()
            self.logger.info(func_name="code_compiler", msg=f"Docker image retrieved {docker_image}")
        except Exception as e:
            self.logger.error(func_name="code_compiler", msg=f"{e}")
            
        #======== Push Supabase Migration Scripts ========
        try:
            log = await repo_manager.run_supabase_migrations(buildargs, docker_image)
            self.logger.info(func_name="code_compiler", msg=f"Supabase migrations docker log results: {log}")

        except Exception as e:
            self.logger.error(func_name="code_compiler", msg=f"Error pushing supabase migration scripts: {e}")
            

        #======== Run docker container and push docker image to registry ========
        try:
            # TODO Debug issue with npm run build failing the first time around.
            # TODO add 60 second timeout around the entire function.
            build_passed, build_output, commit_sha = repo_manager.build_docker_image(commit_message, buildargs, docker_image)
            self.commit_sha = commit_sha
            self.logger.info(func_name="code_compiler", msg=f"Docker User Project Build Result: {build_passed} {build_output}")

        except Exception as e:
            self.logger.error(func_name="code_compiler", msg=f"Error building and pushing user docker image {e} ")
            build_passed, build_output = True, "Unable to reach docker."
        
        # Emit build complete event
        self.emit_event(StreamEvent(
            type="build_complete",
            data={
                "success": build_passed,
                "message": "Build completed successfully" if build_passed else "Build failed",
            },
        ))
 
        if build_passed or state.build_attempts >= MAX_BUILD_ATTEMPTS:
            return Command(goto=DEPLOY_NODE)  
      
        return Command(
            goto=SUPERVISOR_NODE,
            update={
                "current_prompt": f"Fix the following build error: ```{build_output}```",
                "build_attempts": state.build_attempts + 1,
            },
        )

    async def deploy(self, state: AgentState) -> AgentState:
        """This node handles trigger redeployment of the latest Github Repo"""
        self.logger.info(func_name="deploy", msg=f"[DEPLOY_NODE]: Started deploy process")
        state.current_stage = DEPLOY_NODE
        repo_manager: RepoManager = self.tool_runtime_args["repo_manager"]
        
 
        # Emit deploy start event
        self.emit_event(StreamEvent(
            type="deploy_start",
            data={"message": "Starting deployment process"},
        ))
        self.streamer.emit_stream_event("status_update", {"status": "deploying"})

        self.logger.info(func_name="deploy", msg=f"Deploy start event streamed to frontend")

        # Commit and push changes with force push
        #commit_message = create_commit_message(state.supervisor_messages, state.original_query)
        #commit_result = repo_manager.commit_and_push_if_changes(commit_message, force=True)
        push_success, push_message = repo_manager.push(force=True)
        self.logger.info(func_name="deploy", msg=f"Github Push Result in Deploy Node: {push_success} :: {push_message}")

        #
        if not push_success:
            self.emit_event(StreamEvent(
                type="deploy_complete",
                data={
                    "success": False,
                    "message": "Failed to save changes",
                },
            ))
            self.logger.error(func_name="deploy",  msg=f"Error with Github deployment")

            return state

        try:
            #Insert new project deployment after push 
            DatabaseOperations.insert_project_deployment(
                project_id=self.tool_runtime_args["project_id"],
                session_id=self.tool_runtime_args["chat_session_id"],
                git_sha=self.commit_sha
            )
            self.emit_event(StreamEvent(
                type="deploy_complete",
                data={
                    "success": True,
                    "message": "Deployment completed successfully",
                },
            ))
            self.logger.info(func_name="deploy",  msg=f"Deploy completion streamed to frontend and project deployment row inserted for git sha: {self.commit_sha}")
        except Exception as e:
            print("Error (deploy):", e)

            self.emit_event(StreamEvent(
                type="deploy_complete",
                data={
                    "success": False,
                    "message": f"Deployment failed: {e!s}",
                },
            ))
        return state

    async def update_memory(self, state: AgentState) -> AgentState:
        """:Description:
        Function to update memory for a conversation after each run of the agent.
        """
        state.current_stage = MEMORY_NODE
        messages = [HumanMessage(state.original_query), AIMessage("\n".join(state.supervisor_messages))]
        try:
            await add_messages_memory(self.user_id, self.chat_session_id, messages)
            self.logger.info(func_name="update_memory",  msg=f"Added messages to memory for conversation thread thread_id:{self.thread_id}")

        except Exception as e:
            self.logger.error(func_name="update_memory",  msg=f"Error updating memory {e}")
        return state

    
    async def finish_up(self, state: AgentState) -> AgentState:
        self.logger.info(func_name="finish_up",  msg=f"[FINISH_NODE]: Finish up started")

        state.current_stage = FINISH_NODE
        repo_manager = self.tool_runtime_args["repo_manager"]
        repo_manager.cleanup()
        
        state.response = "\n".join(state.supervisor_messages)
        #Deduct credits
        credit_used = DatabaseOperations.get_thread_credit_usage(self.tool_runtime_args["user_id"], self.tool_runtime_args["project_id"], self.tool_runtime_args["thread_id"])
        self.credit_manager.deduct_credits(credit_used, "OPENROUTER_CREDIT","Builder AI Agent", 0.3, {"thread_id": self.tool_runtime_args["thread_id"], "project_id": self.tool_runtime_args["project_id"]})

        # Emit final response event
        self.emit_event(StreamEvent(
            type="final_response",
            data={"content": state.response},
        ))
 
        self.emit_event(StreamEvent(
            type="DONE",
            data={},
        ))
        self.logger.info(func_name="finish_up",   msg=f"Finish node DONE streamed")

        return state

    def get_streamer(self):
        return self.streamer

    async def ainvoke(self, query) -> AgentState:
       
        final_state = await self.graph.ainvoke(
            get_initial_state(query),
            config={
                "configurable": {
                    "thread_id": self.thread_id,
                }
            },
        )
        return AgentState(**final_state)

    async def astream(self, query: str):
        response = None
        current_tool_id = None
        async for token, metadata in self.graph.astream(
            get_initial_state(query),
            stream_mode="messages",
            config={
                "configurable": {
                    "thread_id": self.thread_id,
                }
            },
        ):
            tool_calls = token.additional_kwargs.get("tool_calls", [])
            for tool_call in tool_calls:
                function_info = tool_call.get("function")

                # The first chunk always contains `id`, and sometimes contains `name` as well (or always, might depend on model, not sure)
                if tool_call.get("id"):
                    if current_tool_id is not None:
                        # Emit tool complete
                        self.streamer.emit_stream_event("tool_call_complete", {
                            "tool_id": current_tool_id,
                        })

                    current_tool_id = tool_call["id"]
                else:
                    tool_args = function_info.get("arguments")
                    if tool_args:
                        self.streamer.emit_stream_event("tool_call_token", {
                            "tool_id": current_tool_id,
                            "token": tool_args,
                        })

                tool_name = function_info.get("name")
                if tool_name:
                    # Emit tool start
                    self.streamer.emit_stream_event("tool_call_start", {
                        "tool_id": current_tool_id,
                        "tool_name": tool_name,
                        "tool_args": {},
                    })
                if response is None:
                    response = token
                else:
                    response += token

        return response
