# Developer Agent Architecture Documentation

## Overview

The Developer Agent is the core AI system that powers Cognix's ability to build and modify Next.js applications. It receives user requests through the `/api/builder-agent/stream` endpoint and orchestrates a multi-agent workflow to analyze, plan, implement, build, and deploy code changes.

**File Locations:**
- API Entry Point: `app/api/builder_agent.py`
- Main Graph: `app/agent/developer/__init__.py`
- Supervisor Agent: `app/agent/developer/supervisor/agent.py`
- Coder Agent: `app/agent/developer/coder/agent.py`
- Planner Agent: `app/agent/planner/agent.py`
- Tool-Only Agent Base: `app/agent/tool_only_agent.py`

---

## High-Level Architecture

### Agent Hierarchy

```
DeveloperAgentGraph (Orchestrator - LangGraph StateGraph)
├── DeveloperSupervisorAgent (Planning/Coordination - GPT-5)
│   ├── Tools: 20+ file/search/dependency tools
│   ├── Sub-agents: planner_agent, coder_agent, compile_code
│   └── Max Iterations: 150
│
├── PlannerAgent (Task Breakdown - GPT-5)
│   ├── Input: Product requirements/user request
│   └── Output: Structured list of implementation tasks
│
└── DeveloperCoderAgent (Code Execution - Claude 3.5 Sonnet)
    ├── Tools: File operations, dependency management, migrations
    └── Max Iterations: 50 per invocation
```

### LLM Models Used

Configured in `app/agent/developer/config.py`:
- **Reasoning/Planning**: `openai/gpt-5` (Supervisor, Planner)
- **Code Generation**: `anthropic/claude-3.5-sonnet` (Coder)
- **Quick Operations**: `openai/gpt-4o-mini` (Fast utility tasks)

---

## Detailed Workflow

### Request Entry Point

**File**: `app/api/builder_agent.py:172-186`

```python
@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    return StreamingResponse(stream_developer_agent(request), ...)
```

**Request Parameters:**
- `user_id`: User identifier
- `project_id`: Project identifier
- `chat_session_id`: Chat session for context
- `message`: User's request/instruction
- `thread_id`: Optional - for checkpointing/resuming
- `use_planner`: Boolean - whether to invoke planner (deprecated, always available)
- `resume_node`: Optional - which node to resume from

### Stream Generator

**File**: `app/api/builder_agent.py:119-170`

**Key Steps:**

1. **Validation** (Lines 128-137):
   - Fetch project data from database
   - Validate `repo_url` exists and is a GitHub URL
   - Return error events if validation fails

2. **Environment Setup** (Line 139):
   - Fetch decrypted secrets from database
   - Secrets passed to agent for use in builds

3. **Agent Initialization** (Lines 146-157):
   - Generate or use provided `thread_id` for checkpointing
   - Create `DeveloperAgentGraph` instance with:
     - User/project identifiers
     - Repository ID (extracted from repo_url)
     - Environment variables
     - Product document (PRD markdown)
     - Resume node (for continuing interrupted work)

4. **Execution** (Lines 159-165):
   - Create async task: `developer_agent.ainvoke(message)`
   - Stream events via `developer_agent.get_streamer()`
   - Events forwarded to client as Server-Sent Events (SSE)
   - Wait for task completion

---

## DeveloperAgentGraph - Main State Machine

**File**: `app/agent/developer/__init__.py`

### State Definition

**Class**: `AgentState` (Lines 45-55)

```python
class AgentState(BaseModel):
    original_query: str           # User's initial request
    current_prompt: str           # Current prompt being processed
    build_attempts: int           # Number of build retry attempts
    response: str | None          # Final response to user
    supervisor_messages: list[str] # Messages from supervisor
    current_stage: str            # Current node being executed
```

### Graph Structure

**Method**: `_build_graph()` (Lines 119-145)

**Nodes:**
1. `supervisor` - Supervisor agent planning and coordination
2. `integration` - Check for pending third-party integrations
3. `template` - Render Dockerfile and GitHub Actions templates
4. `code_compile` - Build and validate code in Docker
5. `deploy` - Push to GitHub and trigger deployment
6. `memory` - Update conversation memory
7. `finish` - Cleanup and final response

**Flow:**
```
START
  ↓
supervisor (Always runs)
  ↓
integration (Check for pending integrations)
  ↓ (conditional)
  ├─→ finish (if integration required - pause for user setup)
  └─→ template (if no integration - continue)
       ↓
     code_compile (Build in Docker)
       ↓ (conditional)
       ├─→ supervisor (if build failed and attempts < 5 - retry)
       └─→ deploy (if build passed or max attempts)
            ↓
          memory (Update Mem0/conversation history)
            ↓
          finish (Cleanup and respond)
            ↓
          END
```

**Checkpointing:**
- Uses `SupabaseCheckpointer` for state persistence
- Allows resuming from any node after interruption
- Supports integration workflows that require user input

---

## Node-by-Node Breakdown

### 1. Supervisor Node

**Method**: `supervisor()` (Lines 159-174)
**Purpose**: Main planning and coordination agent

**Steps:**

1. **Update State** (Line 161):
   - Set `current_stage = "supervisor"`
   - Emit "thinking" status to frontend

2. **Invoke Supervisor Agent** (Line 170):
   - Pass `current_prompt` (user request or build error)
   - Supervisor runs up to 150 iterations
   - Uses tools to explore, plan, and execute

3. **Extract Response** (Lines 172-173):
   - Get `final_message` from supervisor response
   - Append to `supervisor_messages` list

**Current Implementation Details:**

The supervisor is a `DeveloperSupervisorAgent` (tool-only agent):
- **System Prompt**: `app/agent/developer/supervisor/prompt.txt`
- **Max Iterations**: 150 (configured in `supervisor/agent.py:78`)
- **Model**: GPT-5 (reasoning model)

**Available Tools** (from `supervisor/agent.py:79-105`):
- **Read/Discovery**: `read_file`, `get_files`, `get_project_structure`, `search_codebase`, `search_files`, `search_content`, `search_symbols`, `file_exists`
- **Orchestration**: `planner_agent`, `coder_agent`, `compile_code`
- **Dependencies**: `check_dependencies`, `install_dependencies`
- **Migrations**: `list_supabase_migrations`
- **Communication**: `progress_update`, `request_user_input`
- **Integrations**: `check_integration`
- **Cleanup**: `delete_file`
- **Finalization**: `final_answer` (must be last tool call)

**Pre-Processing** (`supervisor/agent.py:113-141`):

Before invoking, the supervisor:
1. Extracts project info from `package.json`:
   - Basic info (name, version, description)
   - Runtime dependencies
   - Dev dependencies
2. Fetches chat context from Mem0 memory:
   - Uses `get_chat_context_with_fallback()`
   - 60-second timeout with retries
   - Summarizes conversation history
3. Loads style presets for UI guidance
4. Loads product document (PRD) if available

**Workflow Logic** (from supervisor prompt):

The supervisor follows this mandatory sequence:
1. **Initial Response** - Classify request type (greeting, question, or development task)
2. **Acknowledge & Plan** - Call `progress_update` with short plan
3. **Discovery** - Use search/read tools to understand codebase
4. **Plan Tasks** - Break down into discrete implementation steps
5. **Dependencies** - Install packages if needed via `install_dependencies`
6. **Integrations** - Check if third-party services needed via `check_integration`
7. **Implementation** - Call `coder_agent` for each task
8. **Self-Verification** - Ensure original request fulfilled
9. **Final Summary** - Call `final_answer` with summary

**Key Rules from Prompt:**
- Never call `planner_agent` more than ONCE per request
- Must complete ALL planner tasks before calling `final_answer`
- Use `progress_update` for inform-only messages
- Use `request_user_input` only as LAST RESORT
- `coder_agent` is atomic - one focused unit of work per call
- All source must be under `src/app/*` (App Router)

### 2. Integration Node

**Method**: `integration_check()` (Lines 176-218)
**Purpose**: Pause workflow if third-party integration setup required

**Steps:**

1. **Query Database** (Line 186):
   - Check for pending integrations: `DatabaseOperations.get_pending_integration(project_id)`
   - Returns integration record if one exists with `status != 'completed'`

2. **If Integration Found** (Lines 188-216):
   - Build integration payload with:
     - `serviceName`: Integration type (e.g., "supabase")
     - `projectId`, `threadId`, `chatSessionId`
     - `status`, `created_at`, `currentStep`
   - Emit `integration_required` event to frontend
   - Insert special chat message with `message_component`:
     ```json
     {
       "type": "integration",
       "props": { /* integration_payload */ }
     }
     ```
   - Frontend renders integration setup UI
   - Workflow pauses (returns to finish node)

3. **Conditional Edge** (`_should_finish_after_integration`, Line 153-156):
   - If integration exists: → `finish` node (pause)
   - If no integration: → `template` node (continue)

**Resume After Integration:**
- User completes integration in frontend
- Frontend calls `/stream` again with same `thread_id`
- Checkpointer restores state after integration node
- Workflow continues from template node

**Weakness**: Integration check happens AFTER supervisor has already done work. If supervisor calls `check_integration` tool, the integration is created in DB, but the full supervisor cycle completes before this node checks. More efficient to check at START.

### 3. Template Node

**Method**: `render_workflow_templates()` (Lines 220-275)
**Purpose**: Dynamically render deployment configuration files

**Steps:**

1. **Setup Jinja Environment** (Lines 237-244):
   - Template directory: `app/services/dokku/`
   - Custom delimiters to avoid conflicts:
     - Block: `[% ... %]` (instead of `{% ... %}`)
     - Variable: `[[ ... ]]` (instead of `{{ ... }}`)

2. **Load Templates** (Lines 247-248):
   - `deploy-preview-template.yml.j2` - GitHub Actions workflow
   - `dockerfile.j2` - Docker build configuration

3. **Gather Build Args** (Lines 252-258):
   - **For Dockerfile**: Fetch secret names from repo
     - Used as `ARG` declarations in Dockerfile
     - Allows secrets to be injected during build
   - **For GitHub Actions**: Server URL for callbacks
     - `NEXT_API_URL`: Uses `NGROK_URL` (dev) or `NEXTJS_PROD` (production)
     - Allows GitHub Action to notify Cognix when deployment completes

4. **Render and Write** (Lines 259-271):
   - Render templates with build args
   - Write to repository:
     - `.github/workflows/deploy-preview.yaml`
     - `Dockerfile`
   - Creates `.github/workflows/` directory if needed

**Current Implementation Weakness:**
- Overwrites these files on EVERY request, even if unchanged
- No diffing - always regenerates from template
- Could cause issues if user manually edits these files

**Why This Exists:**
- Dokku deployment requires specific GitHub Action format
- Dockerfile needs dynamic `ARG` declarations for all secrets
- GitHub Action needs callback URL (which changes in dev via ngrok)

### 4. Build Node (Code Compiler)

**Method**: `code_compiler()` (Lines 278-341)
**Purpose**: Validate code compiles and builds successfully

**Steps:**

1. **Check for Changes** (Lines 285-287, commented out):
   - Currently disabled - would skip build if no changes
   - Commented because it was causing issues

2. **Emit Build Start** (Lines 289-293):
   - Stream "building" status to frontend
   - Emit `build_start` event

3. **Create Commit Message** (Line 297):
   - Uses `create_commit_message(supervisor_messages, original_query)`
   - Summarizes all supervisor actions into commit

4. **Fetch Secrets** (Lines 298-300):
   - Get decrypted secrets from database
   - Convert to `buildargs` dict for Docker

5. **Determine Docker Image** (Lines 303-304):
   - Uses `repo_manager.get_docker_image()`
   - Returns `{project_id}:latest` or base image

6. **Run Supabase Migrations** (Lines 307-310):
   - If supervisor created migration files
   - Pushes to Supabase using `supabase db push`
   - Errors logged but don't fail build

7. **Build Docker Image** (Lines 313-320):
   - **Critical Path**: `repo_manager.build_docker_image()`
   - Returns: `(build_passed, build_output, commit_sha)`
   - This is the slowest operation (see detailed breakdown below)
   - Exceptions caught and treated as success (with warning)

8. **Emit Build Complete** (Lines 324-330):
   - Stream result to frontend
   - Include success status and message

9. **Decide Next Node** (Lines 332-341):
   - **If build passed OR max attempts (5) reached**:
     - → `deploy` node (Command with `goto=DEPLOY_NODE`)
   - **If build failed AND attempts < 5**:
     - → `supervisor` node (retry loop)
     - Update state:
       - `current_prompt = "Fix the following build error: {build_output}"`
       - `build_attempts += 1`
     - Supervisor will try to fix and loop back

**Build Docker Image Details** (`repo_manager.py:1169-1240`):

This is the most expensive operation in the entire workflow.

**Phase 1: Build & Test Validation** (Lines 1183-1203):
1. Call `run_docker_command()`:
   - Command: `npm ci && npm run build`
   - Build args: All project secrets as environment variables
   - Image: Project-specific or base Next.js image
   - Commit image: `True` (commits container after success)
   - Timeout: 120 seconds
   - Retries: 2 (total possible time: 240s)

2. **What `run_docker_command` does** (`repo_manager.py:1090-1167`):
   - Creates volume mounts for all non-.git files
   - Runs container detached with command
   - Waits for completion (120s timeout)
   - If successful + `commit_image=True`:
     - Commits container to new image
     - Pushes image to Docker Hub
     - Prunes dangling images
   - On timeout: Retry logic kicks in
   - On API error: Returns success with "Unable to reach docker"

3. Volume mounting strategy (Line 1116):
   ```python
   volumes = {
     f"{abs_repo_path}/{path}": {"bind": f"/app/{path}", "mode": "rw"}
     for path in root_files
     if path != ".git" and not self._is_ignored(path)
   }
   ```
   - Mounts each file individually (not entire directory)
   - Allows live code changes to reflect in container
   - Overhead: Creating mount for every file in repo

4. **Why npm ci runs every time**:
   - Container starts fresh each time
   - No caching of `node_modules`
   - Even if `package.json` unchanged, reinstalls everything
   - For large projects: 30-60s just for dependency installation

**Phase 2: Retrieve Commit SHA** (Lines 1206-1218):
1. Check if repo has changes: `has_changes()`
2. If no changes: Return early (skips deploy)
3. If changes: Commit locally (NOT pushed yet)
4. Extract `commit_sha` for deployment tracking

**Phase 3: Build & Push Final Image** (Lines 1220-1240):
1. Get commit message and timestamp
2. Build production Docker image:
   - Tags with commit SHA: `{project_id}:{commit_sha[:7]}`
   - Uses Dockerfile from template node
   - Includes build args for all secrets
3. Push to Docker Hub registry
4. Return `(success, logs, commit_sha)`

**Current Weaknesses:**
- No build caching - `npm ci` reinstalls everything
- No incremental builds - full rebuild every time
- Runs even for non-code changes (README, comments, etc.)
- Docker container overhead (spin up/down each time)
- 120s timeout often not enough for large Next.js apps
- Retry logic can lead to 240s+ wait times
- No parallel building (could build while supervisor plans next task)

### 5. Deploy Node

**Method**: `deploy()` (Lines 343-398)
**Purpose**: Push code to GitHub and trigger Dokku deployment

**Steps:**

1. **Emit Deploy Start** (Lines 352-356):
   - Stream "deploying" status to frontend
   - Emit `deploy_start` event

2. **Push to GitHub** (Lines 361-362):
   - `repo_manager.push(force=True)`
   - Force push to overwrite remote branch
   - Includes the commit created in build node

3. **Handle Push Failure** (Lines 365-373):
   - If push fails: Emit `deploy_complete` with failure
   - Return early (don't create deployment record)

4. **Create Deployment Record** (Lines 376-381):
   - Insert into `project_deployments` table:
     - `project_id`
     - `session_id` (chat session that triggered deploy)
     - `git_sha` (commit SHA from build node)
   - Used for tracking deployment history

5. **Emit Deploy Complete** (Lines 382-388):
   - Stream success/failure to frontend
   - Include error message if failed

**What Happens After Push:**
- GitHub receives commit on branch (usually `main`)
- GitHub Actions workflow triggers (from template node):
  - Workflow: `.github/workflows/deploy-preview.yaml`
  - Pulls Docker image from registry
  - Deploys to Dokku server
  - Sends callback to Cognix NextJS server with status

**Current Weaknesses:**
- Always deploys, even for iterative development
- No "preview only" mode
- Force push can be dangerous (overwrites history)
- No deployment queuing (concurrent requests conflict)
- Deployment happens before user sees final result

### 6. Memory Node

**Method**: `update_memory()` (Lines 400-412)
**Purpose**: Store conversation in long-term memory (Mem0)

**Steps:**

1. **Format Messages** (Line 406):
   - Create LangChain message objects:
     - `HumanMessage(original_query)` - User's request
     - `AIMessage("\n".join(supervisor_messages))` - Agent responses

2. **Add to Memory** (Line 408):
   - `add_messages_memory(user_id, chat_session_id, messages)`
   - Stores in Mem0 for future context retrieval
   - Enables agent to remember past conversations

3. **Error Handling** (Lines 409-411):
   - Errors logged but don't fail workflow
   - Memory is important but not critical

**Mem0 Integration** (`app/services/mem0/mem0_memory.py`):
- Used for conversation summarization
- Provides context to supervisor in future requests
- Allows "remember when we..." queries

**Current Weakness:**
- Synchronous operation blocks response
- Could be background task
- Errors silently ignored (no retry)

### 7. Finish Node

**Method**: `finish_up()` (Lines 415-434)
**Purpose**: Cleanup and send final response

**Steps:**

1. **Cleanup Repository** (Lines 417-418):
   - `repo_manager.cleanup()`
   - Removes local clone of repository
   - Frees disk space

2. **Format Final Response** (Line 420):
   - Join all supervisor messages: `"\n".join(supervisor_messages)`
   - This becomes the final response to user

3. **Emit Final Response** (Lines 424-427):
   - Stream `final_response` event with content
   - Frontend displays as final AI message

4. **Emit DONE** (Lines 429-432):
   - Stream `DONE` event
   - Signals to frontend that stream is complete
   - Connection can be closed

**Repository Cleanup Details**:
- Deletes temporary directory: `/tmp/{project_id}/`
- Removes git clone
- Staged changes already cleared by vector update

---

## Tool-Only Agent Architecture

**File**: `app/agent/tool_only_agent.py`

This is the base class for both `DeveloperSupervisorAgent` and `DeveloperCoderAgent`.

### Core Mechanism

**Initialization** (Lines 15-53):
1. Store configuration:
   - `name`: Agent identifier
   - `model`: LLM model string
   - `max_iterations`: Maximum tool call loops
   - `tools`: List of available tools
   - `final_answer_tool`: Special tool that ends execution
   - `tool_runtime_args`: Context passed to all tools

2. Create LLM with tool binding:
   - `llm = get_openrouter_llm(model)`
   - Binds all tools + final_answer_tool
   - `tool_choice="any"` - forces tool call every time

3. Build prompt template:
   - System prompt (loaded from file)
   - Chat history placeholder
   - Human input
   - Agent scratchpad (tool call history)

4. Create agent chain:
   - Input mapping → Prompt → LLM with tools

### Execution Loop

**Method**: `arun_agent()` (Lines 138-206)

This is where the magic happens - the core ReAct loop.

**Pseudo-code:**
```python
while count < max_iterations:
    # 1. Invoke LLM to get tool calls
    response = await agent.ainvoke(agent_input)
    tool_calls = response.tool_calls

    # 2. Split into priority and other tools
    priority_tools = [tc for tc in tool_calls if tc.name == "check_integration"]
    other_tools = [tc for tc in tool_calls if tc.name != "check_integration"]

    # 3. Run priority tools sequentially
    for tool_call in priority_tools:
        observation, should_stop = await execute_tool(tool_call)
        if should_stop:
            break  # Integration required - stop immediately

    # 4. Run other tools in parallel
    if other_tools:
        results = await asyncio.gather(*[execute_tool(tc) for tc in other_tools])

    # 5. Append to scratchpad
    agent_scratchpad.extend([response] + all_observations)

    # 6. Check if final_answer was called
    if any(tc.name == final_answer_tool.name for tc in tool_calls):
        return final_answer_args  # Exit loop

    count += 1

return None  # Max iterations reached
```

**Key Features:**

1. **Priority Tool Handling** (Lines 163-178):
   - `check_integration` runs sequentially before others
   - Can short-circuit entire loop if integration needed
   - Prevents wasted work when setup required

2. **Parallel Tool Execution** (Lines 185-189):
   - Non-priority tools run concurrently via `asyncio.gather`
   - Significant speedup when multiple independent operations
   - Example: Reading 5 files happens in parallel

3. **Scratchpad Management** (Line 192):
   - All tool calls and results appended
   - Becomes context for next iteration
   - LLM sees full history of what it's done

4. **Termination Conditions**:
   - `final_answer` tool called (Line 203)
   - Max iterations reached (Line 143)
   - Integration required (Line 176)

### Tool Execution

**Method**: `aexecute_tool()` (Lines 59-132)

**Steps:**

1. **Extract Tool Info** (Lines 60-64):
   - Tool ID, name, and arguments from call

2. **Log Execution** (Lines 66-68):
   - Print: `[AGENT_NAME] tool_id: iteration: tool_name(args)`
   - Helpful for debugging

3. **Emit Stream Event** (Lines 75-82):
   - `tool_call_start` event to frontend
   - Shows user what agent is doing in real-time

4. **Invoke Tool** (Lines 83-87):
   - Async if tool supports it
   - Sync otherwise
   - Passes `RunnableConfig` with `tool_runtime_args`

5. **Special Handling: check_integration** (Lines 89-103):
   - If integration doesn't exist: Return with `should_stop=True`
   - Forces agent to call `final_answer` immediately
   - Prevents further work until user completes setup

6. **Error Handling** (Lines 105-107):
   - Catch all exceptions
   - Return error message as tool output
   - Agent sees error and can adjust

7. **Format Response** (Lines 116-125):
   - Wraps in XML-like structure:
     ```xml
     <tool_call_metadata>
       Tool name: {name}
       Number of tool calls made so far: {count}
     </tool_call_metadata>
     <tool_response>
       {tool_output}
     </tool_response>
     ```
   - Helps LLM understand context of response

8. **Emit Complete Event** (Lines 109-114):
   - `tool_call_complete` event to frontend
   - Updates UI to show tool finished

**Tool Runtime Args**:
Every tool receives these in `config["configurable"]`:
- `project_id`: Current project
- `user_id`: Current user
- `repo_id`: GitHub repository ID
- `chat_session_id`: Conversation ID
- `repo_manager`: RepoManager instance (file operations)
- `streamer`: LlmEventStreamer (send events to frontend)
- `thread_id`: Thread for checkpointing
- `env_vars`: List of environment variable names

---

## Sub-Agent Details

### Planner Agent

**File**: `app/agent/planner/agent.py`
**Invoked by**: Supervisor via `planner_agent` tool

**Purpose**: Convert complex user requests into structured task list

**Input**: Product requirements or multi-feature request

**Output**: Structured JSON with tasks:
```python
{
  "tasks": [
    {
      "description": "What this task accomplishes",
      "task": "Specific instruction for coder agent",
      "style_kit": "UI/UX guidelines if applicable"
    },
    ...
  ]
}
```

**Execution** (`supervisor_tools.py:69-110`):

1. **Emit Planning Status** (Lines 96-97):
   - Stream "planning" status to frontend

2. **Create Planner Instance** (Line 99):
   - Uses reasoning model (GPT-5)
   - Configured with structured output (Pydantic model)

3. **Invoke with Prompts** (Lines 101-102):
   - System prompt: `agent/planner/system_prompt.txt`
   - User prompt: `agent/planner/user_prompt.txt`
   - Variables: `product_document`, `style_presets`

4. **Extract Tasks** (Line 103):
   - Parse structured response
   - Validate task format

5. **Return JSON** (Line 109):
   - Serialized task list
   - Supervisor parses and iterates

**Model Configuration**:
```python
llm = get_openrouter_llm(model).with_structured_output(PlannerAgentResponse)
```
- Forces LLM to return valid Pydantic model
- Ensures consistent task structure

**When Planner is Called**:
- Per supervisor prompt: "3+ distinct features or complete PRD"
- Examples:
  - ✅ "Build a SaaS app with auth, dashboard, and payments"
  - ✅ Full PRD document
  - ❌ "Add a login button"
  - ❌ "Fix the navbar styling"

**Supervisor's Planner Rules**:
1. Call planner at most ONCE per user request
2. After calling, MUST complete ALL tasks
3. Use `progress_update` to announce each task
4. Never call `final_answer` until all tasks done

**Current Weakness**:
- No classification step before calling
- May be invoked unnecessarily for borderline requests
- Single LLM call - no iterative refinement
- No task dependency tracking

### Coder Agent

**File**: `app/agent/developer/coder/agent.py`
**Invoked by**: Supervisor via `coder_agent` tool

**Purpose**: Execute specific development tasks (file operations)

**Input** (`supervisor_tools.py:113-139`):
- `instruction`: Specific task (e.g., "Create login component")
- `context`: Relevant file snippets, dependencies, project config
- `style_kit`: UI/UX guidelines if applicable
- `env_vars`: Available environment variables (from config)

**Tools Available** (`coder/agent.py:54-66`):
- `file_exists` - Check if file exists before operations
- `read_file` - Read file contents
- `create_file` - Create new files
- `edit_file` - Edit existing files
- `enhanced_edit_file` - Advanced editing with better diff handling
- `delete_file` - Remove files
- `check_dependencies` - Verify package installations
- `install_dependencies` - Add npm packages
- `create_supabase_migration` - Create new migration file
- `edit_supabase_migration` - Modify migration file

**Execution Flow** (`coder/agent.py:95-111`):

1. **Emit Coding Status** (Lines 140-141 in supervisor_tools.py):
   - Stream "coding" status to frontend

2. **Format Input** (Line 99):
   - Combines instruction, context, and style_kit into prompt:
     ```xml
     <Instruction>{instruction}</Instruction>
     <Context>{context}</Context>
     <Style Kit>{style_kit or ""}</Style Kit>
     ```

3. **Run Agent Loop** (Line 98):
   - Up to 50 iterations
   - Uses ToolOnlyAgent base class
   - Same ReAct loop as supervisor

4. **Update Vectors** (Line 105):
   - After all file operations complete
   - Updates Pinecone with file embeddings
   - **Synchronous operation** - blocks response

5. **Extract Summary** (Lines 107-109):
   - Get `final_answer` args from coder
   - Contains summary of work done

6. **Return Summary** (Line 111):
   - Returned to supervisor as tool output
   - Supervisor sees what coder accomplished

**System Prompt** (`agent/developer/coder/prompt.txt`):
- Instructions for code style
- File operation patterns
- Best practices for Next.js/React
- How to use tools effectively

**Model**: Claude 3.5 Sonnet (best at code generation)

**Input Mapping** (`coder/agent.py:46-52`):
- `input`: Combined instruction/context/style
- `chat_history`: Previous coder invocations (if multiple)
- `file_snippets`: Currently unused (empty array)
- `env_vars`: Available secrets
- `agent_scratchpad`: Tool call history

**Current Strengths**:
- Focused on single task
- Good at file operations
- Parallel tool execution (read multiple files at once)

**Current Weaknesses**:
- 50 iterations often excessive for simple tasks
- Vector update blocks response (should be async)
- No caching of file reads
- Each invocation is stateless (no memory between supervisor calls)

---

## Memory and Context System

### Chat Memory

**File**: `app/memory/code/chat_memory/chat_memory.py`

**Function**: `get_chat_context_with_fallback()` (Lines 18-48)

**Purpose**: Provide conversation context to supervisor before each request

**Strategy**:
1. **Primary**: Mem0 memory with summarization (60s timeout)
2. **Fallback 1**: Retry Mem0 (network issues)
3. **Fallback 2**: Mem0 without summarization
4. **Fallback 3**: Raw database conversation history

**When Called**:
- In supervisor's `arun()` method before agent loop
- `supervisor/agent.py:117-122`

**What it Returns**:
- List of `BaseMessage` objects (LangChain format)
- Summarized conversation history
- Relevant context for current request

**Configuration**:
- `summarise=True`: Default, uses LLM to condense history
- `max_retries=2`: Retry attempts for Mem0
- `timeout_seconds=60`: Maximum wait time

**Current Weakness**:
- 60-second timeout is excessive
- Blocks supervisor from starting
- Retry logic can add significant latency
- Summarization is another LLM call (adds cost/time)

### Vector Storage (Pinecone)

**File**: `app/services/pinecone/vector.py`

**Purpose**: Enable semantic search over codebase

**Operations**:
1. **Upsert** (`vec_upsert_file_metadata`):
   - Creates embeddings for file content
   - Stores in Pinecone with metadata:
     - `project_id`, `user_id`, `file_path`
     - Chunk of file content
     - Line numbers
2. **Search** (`vec_search_file_metadata`):
   - Used by `search_codebase` tool
   - Semantic search: "find authentication logic"
3. **Delete** (`vec_delete_file_metadata`):
   - Removes embeddings when files deleted

**When Updated**:
- After every coder agent invocation
- `coder/agent.py:105` - `repo_manager.update_vectors()`
- Processes all staged file changes

**Update Flow** (`repo_manager.py:349-364`):
```python
def _update_vectors(self):
    ids_to_delete = []
    vectors_to_upsert = []

    for path, change in self._staged_changes.items():
        if change["action"] in ("create", "edit"):
            vectors_to_upsert.append(create_file_vector_metadata(...))
        elif change["action"] == "delete":
            ids_to_delete.append(f"{project_id}_{path}")

    if vectors_to_upsert:
        vec_upsert_file_metadata(...)  # Synchronous Pinecone API call
    if ids_to_delete:
        vec_delete_file_metadata(...)

    self._staged_changes.clear()
```

**Current Weakness**:
- Synchronous operation
- Blocks coder agent completion
- For large changes: embedding generation is slow
- No batching optimization
- TODO comment in code acknowledges should be async

---

## RepoManager - Repository Operations

**File**: `app/services/github/repo_manager.py`

**Purpose**: Manages local Git clone and file operations

### Initialization

**Method**: `__init__()` (Lines 56-72)

**Steps**:
1. Store identifiers (project_id, user_id, repo_id)
2. Fetch repository via GitHub API
3. Initialize state:
   - `local_path`: None (set during clone)
   - `local_repo`: None (GitPython Repo object)
   - `branch`: "main" (or custom)
   - `_staged_changes`: {} (tracks file operations)
4. Call `setup()`

**Setup Method** (Lines 93-100):
1. Clone repository to `/tmp/{project_id}/`
2. Scan for `eslint` config files
3. Set `lint_config_exists` flag

### File Operations

**Staging Pattern**:
All file operations (create/edit/delete) add to `_staged_changes`:
```python
self._staged_changes[file_path] = {
    "action": "create" | "edit" | "delete",
    "content": file_content_or_None
}
```

Changes are NOT committed immediately - batched for performance.

**Commit Workflow**:
1. Supervisor completes all work
2. Build node calls `build_docker_image()`
3. Inside build: `commit(message)` creates local commit
4. Deploy node calls `push(force=True)`
5. Finally: `cleanup()` removes local clone

### File Ignoring

**Method**: `_is_ignored()` (Lines 74-91)

**Ignored Patterns**:
- `.github/workflows/` (managed by template node)
- `Dockerfile` (managed by template node)
- `.git/` (Git internals)

**Purpose**: Prevent agent from modifying deployment configs

---

## Event Streaming

**File**: `app/util/llm_event_streamer.py`

**Class**: `LlmEventStreamer`

**Purpose**: Stream real-time updates to frontend during execution

**Event Types**:
- `status_update`: Agent status (thinking, planning, coding, building, deploying)
- `tool_call_start`: Tool execution begins
- `tool_call_complete`: Tool execution ends
- `build_start`: Build process starting
- `build_complete`: Build finished (success/failure)
- `deploy_start`: Deployment starting
- `deploy_complete`: Deployment finished
- `integration_required`: User needs to setup integration
- `final_response`: Final AI message
- `DONE`: Stream complete

**Format**:
```
data: {"type": "event_type", "data": {...}}
```

**Async Generator**:
```python
async for event in streamer:
    yield f"data: {json.dumps(event)}\n\n"
```

**Frontend Consumption**:
- EventSource API or fetch with streaming
- Parses SSE format
- Updates UI in real-time

---

## Current Performance Characteristics

### Simple Edit Request ("Fix typo in button text")

**Expected Flow**:
1. Memory fetch: 0.5-5s (can timeout to 60s)
2. Supervisor:
   - Iteration 1: Call `planner_agent` (unnecessary) - 5-10s
   - Iteration 2-3: Search for button file - 3-5s
   - Iteration 4: Call `coder_agent` - 10-20s
     - Coder iteration 1: `search_files` for button - 2s
     - Coder iteration 2: `read_file` - 1s
     - Coder iteration 3: `edit_file` - 2s
     - Coder iteration 4: `final_answer` - 1s
   - Vector update (synchronous): 2-5s
   - Iteration 5: `final_answer` - 1s
3. Integration check: 0.5s
4. Template rendering: 1-2s
5. Build in Docker: 60-240s
   - npm ci: 30-60s
   - npm run build: 30-120s
   - Docker commit + push: 30-60s
6. Deploy: 10-20s
7. Memory update: 2-5s

**Total: 95-372 seconds (1.5-6 minutes)**

With retries, timeouts, and overhead: **Can easily reach 10 minutes**

### Complex PRD ("Build a SaaS app with auth, dashboard, payments")

**Expected Flow**:
1. Memory fetch: 0.5-5s
2. Supervisor:
   - Iteration 1: Call `planner_agent` - 10-30s
     - Planner generates 15-25 tasks
   - Iteration 2-10: Discovery (search codebase) - 20-40s
   - Iteration 11: Install dependencies - 5-10s
   - Iteration 12: Call `coder_agent` (Task 1: Auth components) - 30-60s
     - Coder: 20-40 iterations creating multiple files
   - Vector update: 5-10s
   - Iteration 13: Call `coder_agent` (Task 2: Database migrations) - 20-40s
   - Vector update: 3-5s
   - ... (repeat for 15-25 tasks)
3. Integration check (may require Supabase): 1-2s
4. If integration needed: PAUSE, wait for user
5. Resume: Template rendering: 1-2s
6. Build: 120-240s (large app, complex build)
7. Build fails (TypeScript errors): Loop back to supervisor
8. Supervisor fix attempt 1: 30-60s
9. Build attempt 2: 120-240s
10. Build passes
11. Deploy: 20-40s
12. Memory update: 3-5s

**Total without retries: 15-30 minutes**
**With build failures and retries: 45-90+ minutes**

---

## Known Issues and Weaknesses

### Critical Performance Issues

1. **Sequential Execution** (Impact: High)
   - **Location**: `developer/__init__.py:131-145`
   - **Issue**: All nodes run sequentially, no parallelization
   - **Impact**: Build could run while supervisor plans next task
   - **Fix**: Restructure graph with parallel edges

2. **Excessive LLM Iterations** (Impact: High)
   - **Location**: Supervisor (150 max), Coder (50 max)
   - **Issue**: Simple edits trigger full agent cycles
   - **Impact**: 10-50+ unnecessary LLM calls
   - **Fix**: Add request classification, reduce max iterations

3. **Always Runs Full Build** (Impact: Critical)
   - **Location**: `developer/__init__.py:278`, `repo_manager.py:1169`
   - **Issue**: Even non-code changes trigger full npm build
   - **Impact**: 60-240s per request regardless of change size
   - **Fix**: Skip build for docs/comments, use incremental builds

4. **Docker Container Overhead** (Impact: High)
   - **Location**: `repo_manager.py:1090-1167`
   - **Issue**: Creates new container every build, runs npm ci
   - **Impact**: 30-60s overhead per build
   - **Fix**: Persistent containers, cached node_modules

5. **Synchronous Vector Updates** (Impact: Medium)
   - **Location**: `coder/agent.py:105`, `repo_manager.py:349-364`
   - **Issue**: Blocks response while embedding files
   - **Impact**: 2-10s per coder invocation
   - **Fix**: Background job, async Pinecone upserts

6. **Memory Fetch Timeout** (Impact: Medium)
   - **Location**: `chat_memory.py:24`, `supervisor/agent.py:117`
   - **Issue**: 60s timeout before supervisor even starts
   - **Impact**: Can add 5-60s to every request
   - **Fix**: Reduce timeout to 10s, optimize Mem0 queries

### Architectural Issues

7. **No Request Classification** (Impact: High)
   - **Issue**: All requests treated equally (typo fix = full PRD)
   - **Impact**: Simple edits take minutes instead of seconds
   - **Fix**: Add classification layer, create fast-path for simple edits

8. **Always Deploys** (Impact: Medium)
   - **Location**: `developer/__init__.py:343`
   - **Issue**: No option for "preview only" or "skip deploy"
   - **Impact**: Unnecessary deployments during iteration
   - **Fix**: Add deployment flag, make deploy optional

9. **No Build Caching** (Impact: High)
   - **Location**: `repo_manager.py:1193`
   - **Issue**: `npm ci` reinstalls all dependencies every time
   - **Impact**: 30-60s overhead even if package.json unchanged
   - **Fix**: Cache node_modules, use npm install instead of ci

10. **Planner Overuse** (Impact: Medium)
    - **Location**: Supervisor prompt, unclear triggers
    - **Issue**: May call planner for single-feature requests
    - **Impact**: Extra 10-30s LLM call
    - **Fix**: Strict classification criteria, skip for simple requests

### Code Quality Issues

11. **Error Handling** (Impact: Low)
    - **Location**: Multiple (build node, deploy node, memory)
    - **Issue**: Errors often swallowed or treated as success
    - **Example**: Docker API error returns success
    - **Impact**: Confusing failure modes
    - **Fix**: Proper error propagation and user feedback

12. **Template Overwriting** (Impact: Low)
    - **Location**: `developer/__init__.py:220-275`
    - **Issue**: Always regenerates Dockerfile and GitHub Action
    - **Impact**: User edits lost
    - **Fix**: Diff-based updates, only write if changed

13. **No Deployment Queuing** (Impact: Medium)
    - **Location**: Deploy node
    - **Issue**: Concurrent requests cause conflicts
    - **Impact**: Race conditions, failed deployments
    - **Fix**: Deployment queue per project

14. **Commented Out Logic** (Impact: Low)
    - **Location**: `developer/__init__.py:285-287`
    - **Issue**: Change detection disabled due to bugs
    - **Impact**: Unnecessary builds
    - **Fix**: Fix change detection, re-enable

### Scalability Concerns

15. **Local Git Clones** (Impact: Medium)
    - **Location**: `repo_manager.py:93`
    - **Issue**: Every request clones repo to /tmp
    - **Impact**: Disk space, cleanup on crashes
    - **Fix**: Shared clone with locking, or use GitHub API directly

16. **No Build Pipeline** (Impact: High)
    - **Issue**: Single build attempt, no stages
    - **Impact**: Long wait with no intermediate feedback
    - **Fix**: Multi-stage builds (lint → typecheck → build → test)

17. **Force Push** (Impact: Medium)
    - **Location**: `developer/__init__.py:361`
    - **Issue**: Always force pushes, can overwrite commits
    - **Impact**: Lost work if multiple sessions
    - **Fix**: Proper branch management, fetch before push

---

## Optimization Opportunities

### Quick Wins (Implementation: Days, Impact: 20-40% improvement)

1. **Add request classification**
   - Simple regex/LLM call before supervisor
   - Route to fast-path for: typo fixes, comments, docs, simple CSS
   - Skip planner, reduce supervisor iterations to 10

2. **Make vector updates async**
   - Background task for Pinecone upserts
   - Don't block coder completion
   - User sees response immediately

3. **Skip build for non-code changes**
   - Detect if only markdown/comments changed
   - Skip build node entirely
   - Reduces 60-240s to near-zero

4. **Make deployment optional**
   - Add `skip_deploy` flag to request
   - Allow "preview only" mode for iteration
   - Skip deploy node if flag set

5. **Reduce memory timeout**
   - 60s → 10s timeout for Mem0
   - Faster fallback to database history
   - Reduces worst-case latency

6. **Reduce max iterations**
   - Supervisor: 150 → 50 for most requests
   - Coder: 50 → 20 for simple tasks
   - Forces more focused tool usage

### Medium Wins (Implementation: Weeks, Impact: 50-70% improvement)

7. **Parallel execution**
   - Restructure graph for parallelism
   - Example: Build while supervisor plans next task
   - Requires state management changes

8. **Incremental Docker builds**
   - Cache node_modules between builds
   - Use persistent containers
   - Only rebuild changed modules

9. **Build detection**
   - Check if package.json changed
   - Use `npm install` instead of `npm ci` if unchanged
   - Saves 30-60s per build

10. **WebContainer support**
    - Run builds in browser (like Lovable)
    - Instant feedback, no Docker overhead
    - Requires significant architecture change

11. **Streaming code generation**
    - Start building before all code written
    - Speculative execution
    - Requires coordination between nodes

12. **Multi-stage builds**
    - Lint → Typecheck → Build → Test
    - Fail fast on lint errors
    - Better progress feedback

### Long-term (Implementation: Months, Impact: 80-90+ improvement)

13. **Multi-agent parallelism**
    - Multiple coder agents working simultaneously
    - Requires conflict resolution
    - Dependency tracking between tasks

14. **Predictive pre-execution**
    - Predict likely next steps
    - Pre-execute speculatively
    - Cache results, use if prediction correct

15. **Build pipeline optimization**
    - Use esbuild/swc instead of webpack
    - Skip tests in preview mode
    - Parallel compilation

16. **Shared repository pool**
    - Don't clone per request
    - Shared workspace with locking
    - Reduces clone overhead

---

## Comparison to Lovable

### Likely Lovable Optimizations

Based on their <10 minute performance for complex PRDs:

1. **WebContainers**: In-browser builds, no Docker
2. **Request Classification**: Fast-path for simple edits
3. **Parallel Execution**: Build while planning next tasks
4. **Incremental Builds**: Only rebuild changed modules
5. **Streaming Execution**: Start building before all code ready
6. **Optimized Agents**: Fewer iterations, more focused prompts
7. **Cached Embeddings**: Don't recompute for unchanged files
8. **Optional Deployment**: Preview mode during iteration
9. **Multi-agent Parallelism**: Multiple tasks in parallel
10. **Build Caching**: Persistent build artifacts

### Performance Gaps

| Operation | Cognix (Current) | Lovable (Estimated) | Gap |
|-----------|-----------------|-------------------|-----|
| Simple Edit | 3-10 min | <1 min | 3-10x |
| Complex PRD | 45-90 min | <10 min | 4.5-9x |
| Build Time | 60-240s | 5-30s | 2-8x |
| Memory/Context | 5-60s | <1s | 5-60x |
| Agent Planning | 10-50 calls | 3-10 calls | 3-5x |

---

## Future Improvements Roadmap

### Phase 1: Critical Fixes (Target: 30-40% improvement)
- [ ] Request classification system
- [ ] Async vector updates
- [ ] Skip build for non-code changes
- [ ] Optional deployment
- [ ] Reduce max iterations
- [ ] Optimize memory fetching

### Phase 2: Architecture (Target: 60-70% improvement)
- [ ] Parallel graph execution
- [ ] Incremental Docker builds
- [ ] Build caching strategy
- [ ] WebContainer integration
- [ ] Multi-stage build pipeline

### Phase 3: Advanced (Target: 80-90% improvement)
- [ ] Multi-agent parallelism
- [ ] Streaming code generation
- [ ] Predictive execution
- [ ] Build optimization (esbuild/swc)
- [ ] Shared repository pool

---

## Debugging Guide

### Useful Log Locations

1. **Agent Iterations**:
   - Look for: `[DEVELOPER_SUPERVISOR] tool_id: iteration: tool_name(args)`
   - Shows every tool call and iteration count

2. **Build Logs**:
   - Look for: `PHASE 1: BUILD & TEST VALIDATION`
   - Shows Docker build progress and errors

3. **Coder Agent**:
   - Look for: `[coder_agent #Instruction]`
   - Shows what supervisor asked coder to do

4. **Vector Updates**:
   - Look for: `ENV VARS RETRIEVED` (not vectors, but helpful)
   - Currently minimal vector logging

### Common Issues

1. **Agent Hits Max Iterations**:
   - Check if stuck in loop (reading same files repeatedly)
   - May need clearer instructions in prompt
   - Reduce max_iterations temporarily

2. **Build Timeouts**:
   - Check Docker daemon status
   - Look for npm ci errors in logs
   - May need to increase timeout or fix package.json

3. **Memory Fetch Hangs**:
   - Mem0 service may be down
   - Check timeout logs
   - Will fallback to database after 60s

4. **Integration Loop**:
   - Check if integration status stuck in DB
   - May need manual status update
   - Verify `resume_node` in request

---

## Summary

The Developer Agent is a sophisticated multi-agent system that successfully builds and deploys Next.js applications. However, it suffers from significant performance issues due to:

1. **Sequential execution** - No parallelization opportunities exploited
2. **Excessive iteration** - Agents often over-think simple problems
3. **Always-on build/deploy** - No fast-path for simple changes
4. **Synchronous operations** - Vector updates and memory fetches block
5. **Docker overhead** - Full container lifecycle per build

The architecture is solid but needs optimization at every layer. The good news: most optimizations are incremental improvements to existing code rather than complete rewrites.

Primary focus should be:
1. Request classification (route simple edits to fast-path)
2. Build optimization (skip when possible, cache when not)
3. Async operations (vectors, memory)
4. Parallel execution (restructure graph)

These changes could realistically bring performance from 5-10x slower than Lovable to within 2x, which would be competitive.
