import json

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agent.builder.config import CODING_LLM_MODEL, REASONING_LLM_MODEL
 
 
from app.agent.supervisor_planner.agent import PlannerAgentTask, PlannerAgent
from app.services.github.repo_manager import RepoManager
from app.util.llm_event_streamer import LlmEventStreamer, StreamEvent

@tool()
def normal_response(response: str) -> str:
    """
    ONLY USED AS RESPONSES TO QUESTIONS OR GREETINGS, basically when building is not needed

    ⚠️ CRITICAL LOOP PREVENTION RULE ⚠️
    After calling this tool, your NEXT tool call MUST be:
    - final_answer 

    ❌ NEVER call normal_response twice in a row - this will TERMINATE execution
    ❌ NEVER use this tool to ask questions or "think out loud"
    ❌ NEVER use this tool if you're unsure what to do next - just take action

    This tool is for answering a query that the user has. 

    Args:
    ----
        answer: Clear, user-friendly, informative answers in response to a question by a user. 

    Returns: Confirmation that question was answered

    **ENFORCED**: Consecutive calls will force agent termination with an error.
    
    """
    return f"Successfully sent response: `{response}`. Remember: your NEXT tool must be final_answer."

@tool()
def progress_update(update: str) -> str:
    """Send INFORM-ONLY progress updates to the user. NEVER ask questions - purely informational.

    ⚠️ CRITICAL LOOP PREVENTION RULE ⚠️
    After calling this tool, your NEXT tool call MUST be:
    - An ACTION tool (coder_agent, planner_agent, read_file, search_*, install_dependencies, etc.) OR
    - final_answer (if work is complete)

    ❌ NEVER call progress_update twice in a row - this will TERMINATE execution
    ❌ NEVER use this tool to ask questions or "think out loud"
    ❌ NEVER use this tool if you're unsure what to do next - just take action
    ❌ NEVER use this tool to tell the user to run package manager commands (npm install, pnpm add, yarn, etc.) 
    ❌ NEVER imply the user must take action.

    This tool is for reporting what you're currently doing or need to do or have completed ONLY.
    This tool is for STATUS REPORTING ONLY.
    All actions are performed automatically by the system or other agents.
    
    Args:
    ----
        update: Clear, user-friendly progress message about what you're doing or have completed

    Returns: Confirmation that update was displayed

    Example Usage:
    - ✅ "Installing React Query for data fetching..." [NEXT: install_dependencies]
    - ✅ "Creating user authentication components..." [NEXT: coder_agent]
    - ✅ "Completed all tasks successfully" [NEXT: final_answer]
    - ❌ NEVER: "Should I use TypeScript or JavaScript?" (use request_user_input instead)
    - ❌ NEVER: "Run npm install uuid to install the package" (User can't run this, it is the Cognix Coder Agent responsibility to install the package)
    - ❌ NEVER: "I'm thinking about the best approach..." (just take action)
    - ❌ NEVER: Two progress_updates in a row


    **ENFORCED**: Consecutive calls will force agent termination with an error.

    """
    return f"Successfully displayed progress update: `{update}`. Remember: your NEXT tool must be an ACTION or final_answer."


@tool()
def request_user_input(question: str) -> str:
    """Request user input as LAST RESORT ONLY. Must be immediately followed by final_answer.

    ⚠️ CRITICAL TERMINATION RULE ⚠️
    After calling this tool, your NEXT and ONLY tool call MUST be:
    - final_answer (NO EXCEPTIONS)

    Calling ANY other tool after this will FORCE agent termination with an error.

    **CRITICAL RULES:**
    - Only use when you CANNOT proceed without user clarification
    - Must have exhausted ALL reasonable assumptions
    - Must have done MAXIMUM possible work with available information
    - MUST be immediately followed by final_answer tool call
    - Use this as ABSOLUTE LAST RESORT ONLY

    Before using this tool, ask yourself:
    1. Can I make a reasonable assumption instead? (YES → make assumption, document in final_answer)
    2. Can I proceed with best practices? (YES → proceed, explain choice in final_answer)
    3. Is this blocking ALL possible progress? (NO → continue working on what you can)
    4. Only if truly blocked → Use this tool → Immediately call final_answer

    Args:
    ----
        question: Clear question that requires user input to proceed

    Returns: Confirmation that question was sent to user

    Example Usage:
    - ✅ "I need clarification on authentication method. Should I implement OAuth, email/password, or magic link?" [NEXT: final_answer ONLY]
    - ✅ "Found conflicting database schemas. Which version should I use for the user table?" [NEXT: final_answer ONLY]
    - ❌ NEVER use if you can make a reasonable assumption instead
    - ❌ NEVER call any other tool after this (will force termination)

    **ENFORCED**: Not calling final_answer next will auto-inject it and terminate.

    """
    return f"Successfully sent question to user: `{question}`. ⚠️ Your NEXT tool call MUST be final_answer - NO EXCEPTIONS."


@tool()
async def planner_agent(task_to_be_broken_down: str, config: RunnableConfig):
    """Break down a complex multi-feature request into discrete implementation tasks. Use ONLY ONCE per user request.

    **CRITICAL: Only call this tool if the request involves 3+ distinct features or a full PRD.
    For single features or simple changes, proceed directly to implementation with coder_agent.**

    Args:
    ----
        task_to_be_broken_down: Complete user request or PRD content that needs task breakdown

    Returns: JSON with structured task list - use this to guide your coder_agent calls

    When to Use (ONLY these scenarios):
    - User provides a complete Product Requirements Document (PRD)
    - Request explicitly mentions building "an application" or "a system"
    - Request contains 3+ distinct features (e.g. "auth + dashboard + payments")
    - Request mentions multiple pages AND database AND API routes

    When NOT to Use (proceed directly to coder_agent):
    - Single feature requests ("add a login form", "create a dashboard")
    - Simple modifications ("fix the button styling", "add validation")
    - Requests that are already specific ("create a React component")
    - Follow-up requests to existing work

    **After calling this tool ONCE, immediately proceed to implementation. Do NOT call planner_agent again.**

    """
    streamer: LlmEventStreamer = config["configurable"]["streamer"]
    streamer.emit_stream_event("status_update", {"status": "planning"})

    planner = PlannerAgent(model=REASONING_LLM_MODEL)
    #print("Planner agent tasks to be broken down input", task_to_be_broken_down)
    response = await planner.ainvoke(task_to_be_broken_down)

    tasks: list[PlannerAgentTask] = getattr(response, "tasks", [])

    #print("Response from planner agent", response)

    # if len(tasks) == 0:
    #     log.error("Unable to generate tasks", query=task_to_be_broken_down)
    return response.model_dump_json()



@tool()
async def coder_agent(instruction: str, context: str, style_kit: str, config: RunnableConfig) -> str:
    """Execute specific development tasks by creating, editing, or deleting code files.

    Use this tool to implement individual features or components after breaking down complex
    tasks. The coder agent handles the actual file operations and code implementation.

    Args:
    ----
        instruction: Specific, actionable task (e.g. "Create a login form component with validation")
        context: Required information including file snippets, dependencies, and project details
        style_kit: Guidelines describing additional style guidelines if the instruction is UI/UX related. Could contain (colors, typography, border radius, spacing scale, what theme you are going for(example modern brutalist etc, could reference prominent design styles), etc.) that align with the instruction purpose. Should be a string not JSON object. 
        env_vars: List of environment variables that is available to the user project. 

    Returns: Summary of completed work including files modified and any assumptions made

    Example Usage:
    - Component: coder_agent("Create Button component with shadcn/ui styling", context_bundle)
    - Page: coder_agent("Build user profile page with form and avatar upload", context_bundle)
    - API: coder_agent("Create API route for user authentication", context_bundle)

    Best Practices:
    - Provide specific, single-purpose instructions
    - Include relevant file snippets in context
    - Specify UI requirements and design patterns
    - Include acceptance criteria for completion

    """
    streamer: LlmEventStreamer = config["configurable"]["streamer"]
    streamer.emit_stream_event("status_update", {"status": "coding"})
    # print("Coder agent instructions", instruction)

    #instruction_safe = escape_braces(instruction)
    # print("[coder_agent #Instruction] ", instruction)
    # print("[coder_agent #Context] ", context)
    # print("[coder_agent #Style Kit] ", style_kit)
    # print("[coder_agent] #Env variables: ", config["configurable"]["env_vars"])
    from app.agent.developer.coder.agent import DeveloperCoderAgent

    # if isinstance(context, dict):
    #     context_str = json.dumps(context)  # Convert dict to JSON string
    # elif isinstance(context, str):
    #     context_str = context  # Already a string
    # else:
    #     context_str = str(context)  # Convert other types just in case

    coder_agent = DeveloperCoderAgent(
        model=CODING_LLM_MODEL,
        tool_runtime_args=config["configurable"],
    )

    # Get the summaries.
    return await coder_agent.ainvoke(instruction=instruction, context=context, style_kit=style_kit)


@tool()
def compile_code(config: RunnableConfig) -> str:
    """Run the full project build to validate all code changes and ensure production readiness.

    Use this tool after implementing features to ensure everything compiles correctly,
    all TypeScript types are valid, and the project is ready for deployment.

    Returns: Build results with success status and any error messages

    Example Usage:
    - After implementation: compile_code()

    When to Use:
    - Before marking work as complete
    """
    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    streamer: LlmEventStreamer = config["configurable"]["streamer"]

    streamer.emit_event(
        StreamEvent(
            type="build_start",
            data={"message": "Starting build process"},
        ),
    )

    try:
        # TODO Debug issue with npm run build failing the first time around.
        # TODO add 60 second timeout around the entire function.
        build_passed, build_output = repo_manager.run_docker_command(
            "npm run build", True,
        )
    except Exception as e:
        print("Error (code_compiler):", e)
        build_passed, build_output = True, "Unable to reach docker."

    # Emit build complete event
    streamer.emit_event(
        StreamEvent(
            type="build_complete",
            data={
                "success": build_passed,
                "message": "Build completed successfully"
                if build_passed
                else "Build failed",
            },
        ),
    )

    print("Build Result", build_passed, build_output)
    return json.dumps(
        {
            "build_passed": build_passed,
            "build_output": build_output[:4000],
        },
    )

def escape_braces(text: str) -> str:
    return text.replace("{", "{{").replace("}", "}}")
