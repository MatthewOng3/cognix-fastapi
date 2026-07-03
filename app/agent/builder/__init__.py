import asyncio
from enum import Enum
from typing import List, Literal, Optional
from datetime import datetime, timezone

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel

from app.agent.agent_checkpointer import SupabaseCheckpointer
from app.agent.builder.developer.executor import TaskExecutor
from app.agent.builder.supervisor.agent_graph import SupervisorGraph
from app.agent.builder.supervisor.task_types import SupervisorCoderAgentTask
from app.agent.builder.supervisor.utils import build_tsc_fix_prompt
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.developer.utils import create_commit_message
from app.agent.env_vars import get_user_project_envs
from app.agent.file_cache import FileCache
from app.config import settings
from app.credits.credit_management import CreditManagement
from app.database.operations import DatabaseOperations
from app.database.schemas import MessageRole, ProjectIntegrationSchema
from app.services.github.repo_manager import RepoManager
# from app.services.zep.zep_memory import add_messages_memory
from app.services.mem0.mem0_add_memory import add_user_messages_memory
from app.services.mem0.mem0_memory import add_messages_memory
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
    tasks: List[SupervisorCoderAgentTask]
    response: str | None

    ## Fields related to Supervisor agent
    supervisor_messages: list[str]

    current_stage: str
    integration_required: bool
    deploy_errors: Optional[str] = None


BUILD_DOCKER_FLAKY_ERROR_MSG = "Could not read package.json: Error: ENOENT: no such file or directory, open '/package.json'"

MAX_ITERATIONS = 3
MAX_BUILD_ATTEMPTS = 3

SUPERVISOR_NODE = "supervisor"
INTEGRATION_NODE = "integration"
DEVELOPER_NODE = "developer"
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
        tasks = [],
        supervisor_messages=[],
        current_stage="",
        integration_required=False
    )


class BuilderAgentGraph:
    def __init__(
        self,
        user_id: str,
        project_id: str,
        repo_id: int,
        chat_session_id: str,
        thread_id: str,
        env_vars: List[str] = [],
        product_document: str | None = None,
        resume_node: str | None = None,
        architecture_doc: str | None = None,
        resume_from_checkpoint: bool = False,
    ):
        self.user_id = user_id
        self.project_id = project_id
        self.repo_id = repo_id
        self.chat_session_id = chat_session_id
        self.product_document = product_document
        self.thread_id = thread_id
        self.resume_from_checkpoint = resume_from_checkpoint
        self.check_pointer = SupabaseCheckpointer(
            resume_node=resume_node,
            resume_enabled=resume_from_checkpoint,
        )
        self.streamer = LlmEventStreamer()
        self.commit_sha = None
        self.credit_manager = CreditManagement(user_id)

        tool_runtime_args: ToolRuntimeArgs = {
            "project_id": project_id,
            "user_id": user_id,
            "repo_id": repo_id,
            "chat_session_id": chat_session_id,
            "repo_manager": RepoManager(project_id=project_id, user_id=user_id, repo_id=repo_id, chat_session_id=chat_session_id, thread_id=thread_id, streamer=self.streamer),
            "streamer": self.streamer,
            "thread_id": thread_id,
            "env_vars": env_vars,
            "architecture_doc": architecture_doc
        }

        self.tool_runtime_args = tool_runtime_args

        self.graph = self._build_graph()
        self.file_cache = FileCache(max_size_mb=100)
        self.supervisor_graph = SupervisorGraph(
            chat_args=self.tool_runtime_args,
            product_document=product_document,
            file_cache=self.file_cache
        )

        if self.product_document:
            print(f"[DEVELOPER_SUPERVISOR] Using product document of length {len(self.product_document)}")
        else:
            print("[DEVELOPER_SUPERVISOR] No product document found.")
        self.logger = AppLogger("app/agent/builder/__init__", project_id, chat_session_id, thread_id)
 
    def _classify_run_status(self, state: AgentState | None, error_message: str | None = None) -> str:
        """
        Map the end of a builder flow to project_build_run.status.

        - Integration interruptions and non-build flows are stored as cancelled so they
          don't count as the project's first real completed build.
        - Any actual build flow with deploy/build errors is failed.
        - Only successful end-to-end build flows are completed.
        """
        if error_message:
            return "failed"

        if state is None:
            return "failed"

        actual_build_flow = (
            self.supervisor_graph.requires_build_pipeline
            and not state.integration_required
            and len(state.tasks) > 0
        )

        if not actual_build_flow:
            return "cancelled"

        if state.deploy_errors:
            return "failed"

        return "completed"

    def _persist_project_build_run(
        self,
        started_at: datetime,
        state: AgentState | None = None,
        error_message: str | None = None,
    ) -> None:
        completed_at = datetime.now(timezone.utc)
        status = self._classify_run_status(state, error_message)
        total_cost = DatabaseOperations.get_thread_credit_usage(
            self.tool_runtime_args["user_id"],
            self.tool_runtime_args["project_id"],
            self.tool_runtime_args["thread_id"],
        )

        DatabaseOperations.insert_project_build_run(
            project_id=self.tool_runtime_args["project_id"],
            thread_id=self.tool_runtime_args["thread_id"],
            status=status,
            started_at=started_at.isoformat(),
            completed_at=completed_at.isoformat(),
            duration_ms=int((completed_at - started_at).total_seconds() * 1000),
            error_message=error_message,
            total_cost=total_cost,
        )

    def _build_graph(self):
        agent_graph = StateGraph(AgentState)
        agent_graph.add_node(SUPERVISOR_NODE, self.supervisor)
        agent_graph.add_node(INTEGRATION_NODE, self.integration_check)
        agent_graph.add_node(DEVELOPER_NODE, self.developer_coordinator)
        agent_graph.add_node(DEPLOY_NODE, self.deploy)

        agent_graph.add_node(BUILD_NODE, self.pre_deploy)
        #agent_graph.add_node(BUILD_NODE, self.build_project)
        agent_graph.add_node(TEMPLATE_NODE, self.render_workflow_templates)
        agent_graph.add_node(MEMORY_NODE, self.update_memory)
        agent_graph.add_node(FINISH_NODE, self.finish_up)

        #agent_graph.add_edge(START, FINISH_NODE)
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
                "continue": DEVELOPER_NODE,
                "skip": MEMORY_NODE,
            },
        )
        # agent_graph.add_edge(DEVELOPER_NODE, TEMPLATE_NODE)
        agent_graph.add_edge(DEVELOPER_NODE, BUILD_NODE)
        #agent_graph.add_edge(TEMPLATE_NODE, BUILD_NODE)
        agent_graph.add_edge(BUILD_NODE, DEPLOY_NODE)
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
        if self.supervisor_graph.requires_build_pipeline:
            return "continue"
        return "skip"

    def _should_finish_after_integration(self, state: AgentState) -> str:
        """Determine if we should finish after integration check or continue to template. Check if integration pending or no tasks generated."""
        #integration = DatabaseOperations.get_pending_integration(self.tool_runtime_args["project_id"])
        return "skip" if state.integration_required or len(state.tasks) == 0 else "continue"

    async def supervisor(self, state: AgentState) -> AgentState:
        """
        :Description:
            Invokes supervisor agent graph to perform research and generate tasks for developer.
        """
        self.logger.info(func_name="supervisor", msg=f"[SUPERVISOR_NODE]: Started supervisor agent node")
        state.current_stage = SUPERVISOR_NODE
        
        # Emit thinking status  
        self.emit_event(StreamEvent(
            type="status_update",
            data={"status": "thinking"},
        ))
        
        self.logger.info(func_name="supervisor", msg=f"Current prompt {state.current_prompt}")

        #Add user message to mem0 memory
        try:
            user_mem_result = add_user_messages_memory(self.tool_runtime_args["user_id"], self.tool_runtime_args["project_id"], self.tool_runtime_args["chat_session_id"], self.tool_runtime_args['thread_id'], [HumanMessage(state.current_prompt)])
            
        except Exception as e:
            self.logger.error(func_name="supervisor", msg=f"Error with adding user memory to mem0 {e}")

        #Invoke graph with current prompt
        supervisor_result = await self.supervisor_graph.ainvoke(state.current_prompt)
        
        message = getattr(supervisor_result, "response", "Unable to get message from Cognix")
        task_list = getattr(supervisor_result, "task_list")

        state.tasks = task_list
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
                "createdAt": integration["created_at"],
                "currentStep": 0
            }

            #Content component that nextjs will interpret and render appropriately  
            sent_content_component = {"type": "integration", "props": integration_payload}
            self.emit_event(StreamEvent(
                type="integration_required",
                data= sent_content_component,
            ))

            # Update state to indicate integration is required
            state.integration_required = True
             
            self.logger.info(func_name="integration_check",  msg=f"Pending integration sent to frontend: {integration}")

        return state

    async def developer_coordinator(self, state: AgentState) -> AgentState:
        """
        :Description:
            Use task list from supervisor node to pass in the executor which executes tasks by calling
            coder agents either sequentially or parallel.
        """
        self.logger.info(func_name="developer_coordinator", msg=f"[DEVELOPER_COORDINATOR_NODE]: Started developer coordinator node")
        state.current_stage = DEVELOPER_NODE

        #If no tasks print an error
        if not state.tasks:
            self.logger.error(func_name="developer_coordinator", msg=f"No tasks for developer")

        coding_task_executor = TaskExecutor(tasks=state.tasks, tool_runtime_args=self.tool_runtime_args, streamer=self.streamer, file_cache=self.file_cache)
        await coding_task_executor.execute_all_sequential()

        #TODO Maybe propogate if any errors , although not sure what errors there would be

        return state

    async def pre_deploy(self, state: AgentState) -> Command:
        """
        :Description:
            Runs any pre deploy functions such as:
                1. Creating commit message
                2. Pushing Supabase Migrations
                3. Staging the commit
            
            LEGACY used to be building the docker image and running npm run build to first see if code compiles.
        """
        self.logger.info(func_name="coder_compiler", msg=f"[BUILD_NODE] Started build node process")
        state.current_stage = BUILD_NODE
        repo_manager = self.tool_runtime_args["repo_manager"]

        # Check for changes first
        if not repo_manager.has_changes():
            self.logger.info(func_name="code_compiler",  msg=f"Skipping build node as no changes")
            return Command(goto=DEPLOY_NODE)

    
        # self.emit_event(StreamEvent(
        #     type="build_start",
        #     data={"message": "Starting build process"},
        # ))
        # self.logger.info(func_name="pre_deploy",  msg=f"Build Attempt: {state.build_attempts}")

        # ======== TypeScript Check ========
        if state.build_attempts < MAX_BUILD_ATTEMPTS:
            
            self.streamer.emit_stream_event("status_update", {
                "status": "Reviewing"
            })

            tsc_passed, tsc_errors = repo_manager.run_typescript_check()
            
            if not tsc_passed:
                self.logger.info(
                    func_name="pre_deploy",
                    msg=f"TypeScript errors on attempt {state.build_attempts + 1}:\n{tsc_errors}"
                )

                # self.streamer.emit_stream_event("status_update", {
                #     "status": "fixing_errors",
                #     "message": f"Found errors, fixing automatically (attempt {state.build_attempts + 1} of {MAX_BUILD_ATTEMPTS})..."
                # })

                fix_prompt = build_tsc_fix_prompt(tsc_errors, state.original_query)

                return Command(
                    goto=SUPERVISOR_NODE,
                    update={
                        "current_prompt": fix_prompt,
                        "build_attempts": state.build_attempts + 1,
                    }
                )

            self.logger.info(func_name="pre_deploy", msg="TypeScript check passed")

        # Create commit message
        commit_message = create_commit_message(state.supervisor_messages, state.original_query)
        
        #secrets = DatabaseOperations.get_decrypted_secrets(self.project_id)
        # Convert list of dicts into build args dict
        #buildargs = {s["secret_name"]: s["secret_value"] for s in secrets}
        #buildargs = get_user_project_envs(project_id=self.tool_runtime_args["project_id"])

        #======== Get Project Docker image =======
        # try:
        #     #docker_image = repo_manager.get_dev_image()
        #     docker_image = await repo_manager.get_docker_image_async()
        #     self.logger.info(func_name="pre_deploy", msg=f"Docker image retrieved {docker_image}")
        # except Exception as e:
        #     self.logger.error(func_name="pre_deploy", msg=f"{e}")
        
        #======== Push Supabase Migration Scripts ========
        try:
            log = await repo_manager.run_supabase_migrations_cognix_hub()
            self.logger.info(func_name="pre_deploy", msg=f"Supabase migrations docker log results: {log}")
        except Exception as e:
            self.logger.error(func_name="pre_deploy", msg=f"Error pushing supabase migration scripts: {e}")
            

       
        #======== Run docker container and push docker image to registry ========
        try:
            commit_sha = repo_manager.generate_commit(commit_message)
            build_passed, build_output  = True, "Build successful"
            self.commit_sha = commit_sha
            #self.logger.info(func_name="pre_deploy", msg=f"Docker User Project Build Result: {build_passed} {build_output}")

        except Exception as e:
            self.logger.error(func_name="pre_deploy", msg=f"Error generating commit {e} ")
            build_passed, build_output = True, "Unable to reach docker."

        # ✅ Emit build_complete with detailed output
        # self.emit_event(StreamEvent(
        #     type="build_complete",
        #     data={
        #         "success": build_passed,
        #         "message": "Build completed successfully" if build_passed else "Build failed",
        #         "buildOutput": build_output if build_passed else None,
        #         "error": build_output if not build_passed else None,
        #     },
        # ))
        
        # if build_passed or state.build_attempts >= MAX_BUILD_ATTEMPTS:
        #     return Command(goto=DEPLOY_NODE)  
        
        # return Command(
        #     goto=SUPERVISOR_NODE,
        #     update={
        #         "current_prompt": f"Fix the following build error: ```{build_output}```",
        #         "build_attempts": state.build_attempts + 1,
        #     },
        # )
        return state

    async def deploy(self, state: AgentState) -> AgentState:
        """
        :Description
            Handles deployment of generated code. Pushes code to user github.
            Recording Project Deployments.

        """

        self.logger.info(func_name="deploy", msg=f"[DEPLOY_NODE]: Started deploy process")
        state.current_stage = DEPLOY_NODE
        
        repo_manager: RepoManager = self.tool_runtime_args["repo_manager"]
        self.streamer.emit_stream_event("status_update", {"status": "deploying"})
        # Emit deploy start event
        self.emit_event(StreamEvent(
            type="deploy_start",
            data={"message": "Updating application codebase"},
        ))
        dokku = repo_manager.dokku_client

        # Snapshot BEFORE touching anything
        baseline = dokku.get_log_snapshot()

        #self.streamer.emit_stream_event("status_update", {"status": "deploying"})

        # Commit and push changes with force push
        push_success, push_message = repo_manager.push(force=True)
        self.logger.info(func_name="deploy", msg=f"Github Push Result in Deploy Node: {push_success} :: {push_message}")

        
        #Update container preview
        update_res, update_msg = await repo_manager.update_preview_container()

        if not push_success:
            state.deploy_errors = push_message
            self.emit_event(StreamEvent(
                type="deploy_complete",
                data={
                    "error": push_message,
                    "success": False,
                    "message": "Failed to push code to github",
                },
            ))
            self.logger.error(func_name="deploy",  msg=f"Error with Github deployment")

            return state
        elif not update_res:
            state.deploy_errors = update_msg
            self.emit_event(StreamEvent(
                type="deploy_error",
                data={
                    "error": update_msg,
                    "success": False,
                    "message": f"Failed to update preview container",
                },
            ))
            self.logger.error(func_name="deploy",  msg=f"Error with syncing code to dokku")

            return state

        try:
            # # Check for hot-reload errors after sync
            # healthy, error_text = await repo_manager.check_preview_health()
            healthy, error_text = await asyncio.to_thread(
                dokku.wait_for_nextjs_ready,
                baseline=baseline,
                timeout=60,
            )

            if healthy:
                DatabaseOperations.insert_project_deployment(
                    project_id=self.tool_runtime_args["project_id"],
                    session_id=self.tool_runtime_args["chat_session_id"],
                    git_sha=self.commit_sha,
                    status="Success",
                    is_successful=True
                )
                self.emit_event(StreamEvent(
                    type="deploy_complete",
                    data={"success": True, "message": "Codebase updated successfully"},
                ))
            else:
                state.deploy_errors = error_text
                DatabaseOperations.insert_project_deployment(
                    project_id=self.tool_runtime_args["project_id"],
                    session_id=self.tool_runtime_args["chat_session_id"],
                    git_sha=self.commit_sha,
                    status="Failed",
                    is_successful=False
                )
                self.emit_event(StreamEvent(
                    type="deploy_error",
                    data={"success": False, "message": "Deploy errors detected", "error": error_text},
                ))

        except Exception as e:
            self.logger.error(func_name="deploy", msg=f"Error: {e}")
            self.emit_event(StreamEvent(
                type="deploy_error",
                data={"success": False, "message": f"Deployment failed: {e!s}", "error": str(e)},
            ))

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

    async def update_memory(self, state: AgentState) -> AgentState:
        """:Description:
        Function to update memory for a conversation after each run of the agent.
        """
        state.current_stage = MEMORY_NODE
        messages = [HumanMessage(state.original_query), AIMessage("\n".join(state.supervisor_messages))]
        try:
            #await add_messages_memory(self.user_id, self.chat_session_id, messages)
            self.logger.info(func_name="update_memory",  msg=f"Added messages to memory for conversation thread thread_id:{self.thread_id}")

        except Exception as e:
            self.logger.error(func_name="update_memory",  msg=f"Error updating memory {e}")
        return state

    
    async def finish_up(self, state: AgentState) -> AgentState:
        self.logger.info(func_name="finish_up",  msg=f"[FINISH_NODE]: Finish up started")

        state.current_stage = FINISH_NODE
        repo_manager = self.tool_runtime_args["repo_manager"]
        
        
        state.response = "\n".join(state.supervisor_messages)
        #Deduct credits
        credit_used = 1#DatabaseOperations.get_thread_credit_usage(self.tool_runtime_args["user_id"], self.tool_runtime_args["project_id"], self.tool_runtime_args["thread_id"])
        self.logger.info(
            func_name="finish_up",
            msg=(
                f"Preparing credit deduction for user_id={self.tool_runtime_args['user_id']} "
                f"project_id={self.tool_runtime_args['project_id']} "
                f"thread_id={self.tool_runtime_args['thread_id']} credit_used={credit_used}"
            ),
        )
        try:
            deduction_result = await asyncio.wait_for(
                asyncio.to_thread(
                    self.credit_manager.deduct_credits,
                    credit_used,
                    "OPENROUTER_CREDIT",
                    "Builder AI Agent",
                    0.3,
                    {
                        "thread_id": self.tool_runtime_args["thread_id"],
                        "project_id": self.tool_runtime_args["project_id"],
                    },
                ),
                timeout=15,
            )
            self.logger.info(
                func_name="finish_up",
                msg=f"Credit deduction complete: {deduction_result}",
            )
        except asyncio.TimeoutError:
            self.logger.error(
                func_name="finish_up",
                msg=(
                    "Credit deduction timed out after 15s "
                    f"user_id={self.tool_runtime_args['user_id']} "
                    f"project_id={self.tool_runtime_args['project_id']} "
                    f"thread_id={self.tool_runtime_args['thread_id']}"
                ),
            )
        except Exception as e:
            self.logger.error(
                func_name="finish_up",
                msg=f"Credit deduction failed: {e}",
            )
        
        # Emit final response event
        # self.emit_event(StreamEvent(
        #     type="final_response",
        #     data={"content": state.response},
        # ))
 
        self.emit_event(StreamEvent(
            type="DONE",
            data={},
        ))

        #Update pending vector embeddings
        repo_manager.flush_pending_vector_index()
        #repo_manager.cleanup()
        self.logger.info(func_name="finish_up",   msg=f"Finish node DONE streamed")

        return state

    def get_streamer(self):
        return self.streamer

    async def ainvoke(self, query) -> AgentState:
        started_at = datetime.now(timezone.utc)
        await self.tool_runtime_args["repo_manager"].async_setup()
        final_state: AgentState | None = None
        try:
            initial_state = {} if self.resume_from_checkpoint else get_initial_state(query)
            raw_state = await self.graph.ainvoke(
                initial_state,
                config={
                    "configurable": {
                        "thread_id": self.thread_id,
                    }
                },
            )
            final_state = AgentState(**raw_state)
        except Exception as e:
            self._persist_project_build_run(started_at=started_at, state=final_state, error_message=str(e))
            raise
        self._persist_project_build_run(started_at=started_at, state=final_state)
        return final_state

    async def astream(self, query: str):
        await self.tool_runtime_args["repo_manager"].async_setup()
        response = None
        current_tool_id = None
        initial_state = {} if self.resume_from_checkpoint else get_initial_state(query)
        async for token, metadata in self.graph.astream(
            initial_state,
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
