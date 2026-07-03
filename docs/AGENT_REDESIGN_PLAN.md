# Agent Architecture Redesign Plan

**Version:** 1.0
**Date:** 2025-01-XX
**Status:** Planning Phase
**Objective:** Complete overhaul of the developer agent system to achieve 5-10x performance improvement

---

## Executive Summary

The current multi-agent architecture (Supervisor → Planner → Coder) suffers from fundamental design flaws that result in 5-10x slower performance compared to competitors like Lovable. Key issues include:

- **Massive context loss** between agents (files re-read 3-4 times per request)
- **Poor termination logic** (final_answer requirement works inconsistently)
- **No human-in-the-loop capability** (cannot pause/resume or ask questions mid-execution)
- **Excessive iteration counts** (150 + 50 + 50 = 250+ LLM calls for simple tasks)
- **Fragile checkpointing** (only works at node boundaries, cannot interrupt mid-execution)

This document outlines a complete redesign using a **hybrid architecture**: single coordinating agent with specialized tool-LLM combinations and proper state management.

**Expected Outcomes:**
- Simple edits: 10 min → <1 min (10x improvement)
- Feature implementation: 20-30 min → 3-5 min (6-10x improvement)
- Complex PRDs: 60+ min → 10-15 min (4-6x improvement)

---

## Table of Contents

1. [Problem Analysis](#problem-analysis)
2. [Architecture Overview](#architecture-overview)
3. [Detailed Design](#detailed-design)
4. [Implementation Phases](#implementation-phases)
5. [Migration Strategy](#migration-strategy)
6. [Testing Plan](#testing-plan)
7. [Risk Mitigation](#risk-mitigation)
8. [Success Metrics](#success-metrics)

---

## Problem Analysis

### Current Architecture Flaws

#### 1. Data Loss Between Agents

**Problem:**
```python
# Supervisor reads files
supervisor_agent.run(query)
  → read_file("src/app/auth/login/page.tsx")
  → read_file("src/app/layout.tsx")
  → read_file("package.json")

# Calls coder with serialized context
coder_agent.run(instruction, context_string)
  → RE-READS all files again (context is just instructions)
  → read_file("src/app/auth/login/page.tsx")  # DUPLICATE!
  → read_file("src/app/layout.tsx")  # DUPLICATE!
```

**Impact:**
- 3-4x file reads for every request
- Each read is an I/O operation (2-5 seconds)
- Pinecone vector searches repeated unnecessarily
- Database queries for project structure repeated

**Quantified Cost:**
- Simple edit with 3 file reads: 9-12 duplicate reads
- Complex PRD with 20 file reads: 60-80 duplicate reads
- At 2-3s per read: 120-240s wasted on duplicates alone

#### 2. Fragile Termination Logic

**Problem:**
```python
# Supervisor prompt says:
"CRITICAL: final_answer is the ONLY way to end execution"
"MUST be immediately followed by final_answer"
"Never call progress_update twice in a row"

# But also says:
"Use progress_update for INFORM-ONLY updates"
"Only use request_user_input as LAST RESORT, must be followed by final_answer"

# Result: Agent gets confused
supervisor.run(query)
  → progress_update("Starting...")
  → progress_update("Still working...")  # Violates rules!
  → progress_update("Almost done...")  # Infinite loop!
  → Never calls final_answer
```

**Impact:**
- 50% of runs fail to terminate properly
- Agent stuck in infinite loops
- Timeouts after max iterations (150)
- User sees no response

**Root Cause:**
- Termination via tool call (final_answer) is anti-pattern
- LangGraph should handle termination via Command or graph structure
- Conflicting rules in 630-line prompt confuse agent

#### 3. No Human-in-the-Loop

**Problem:**
```python
# Current design CANNOT pause mid-execution
supervisor.run(query)
  → discover codebase
  → create plan with 10 tasks
  → start implementing
  → realize user wants OAuth not email/password
  → NO WAY TO ASK USER
  → makes wrong assumption
  → implements 10 tasks incorrectly
```

**Impact:**
- Agent makes wrong assumptions
- User cannot provide feedback until end
- Must re-run entire workflow to fix
- Wastes 30-60 minutes on wrong direction

**Why It Happens:**
- No interrupt mechanism in current graph
- request_user_input tool exists but doesn't actually pause
- Checkpointing only at node boundaries, not mid-node

#### 4. Excessive Iteration Counts

**Current Flow:**
```
Supervisor (max 150 iterations):
  Iteration 1: Call planner_agent
  Iteration 2-10: Discovery (search files)
  Iteration 11-20: Read files
  Iteration 21: Call coder_agent (task 1)
    → Coder (max 50 iterations):
        Iteration 1-5: Re-read files
        Iteration 6-20: Create files
        Iteration 21: final_answer
  Iteration 22: Call coder_agent (task 2)
    → Coder (max 50 iterations):
        Iteration 1-5: Re-read files again
        Iteration 6-25: Edit files
        Iteration 26: final_answer
  ...
  Iteration 140: final_answer
```

**Total iterations for 3-task request:**
- Supervisor: 150 max (typically 40-80)
- Planner: 1 LLM call
- Coder task 1: 50 max (typically 20-30)
- Coder task 2: 50 max (typically 20-30)
- Coder task 3: 50 max (typically 20-30)
- **Total: 60-170 LLM calls**

**For comparison, should be:**
- Classification: 1 call
- Planning: 1 call (if needed)
- Main agent: 10-20 calls total
- **Total: 12-22 LLM calls (5-10x reduction)**

#### 5. No Shared State/Memory

**Problem:**
```python
class DeveloperSupervisorAgent(ToolOnlyAgent):
    def __init__(self):
        self.chat_history = []  # Local to supervisor

class DeveloperCoderAgent(ToolOnlyAgent):
    def __init__(self):
        self.chat_history = []  # Local to coder, DIFFERENT!
```

**Impact:**
- Coder doesn't know what supervisor discovered
- Coder re-discovers project structure
- Each coder invocation is stateless (loses context from previous)
- No cumulative learning within single request

#### 6. Poor Checkpointing

**Current Implementation:**
```python
# Checkpoints saved at node boundaries only
graph.compile(checkpointer=SupabaseCheckpointer())

# Can only resume from these points:
- After supervisor node
- After integration node
- After build node
- After deploy node

# CANNOT resume from:
- Middle of supervisor's 150 iterations
- Middle of coder's 50 iterations
- While waiting for user input
- During file operations
```

**Impact:**
- Integration flow requires full restart
- User questions require full restart
- Build failures require full restart from supervisor
- Cannot implement progressive web app pattern

### Performance Benchmarks - Current System

Based on production logs and user reports:

| Request Type | Files Read | LLM Calls | Time (Current) | Primary Bottleneck |
|--------------|-----------|-----------|----------------|-------------------|
| Simple typo fix | 5 | 40-80 | 3-10 min | Unnecessary planning + re-reads |
| Add component | 10 | 60-120 | 10-20 min | Coder re-reads + supervisor overhead |
| Feature (auth) | 20 | 100-200 | 20-40 min | Multiple coder calls, each re-reads |
| Complex PRD | 50+ | 200-400+ | 45-90+ min | All of the above + build retries |

**Key Findings:**
- 60-70% of time spent on duplicate work (re-reads, re-analysis)
- 20-30% of time spent on agent coordination overhead
- 10-20% of time spent on actual implementation

---

## Architecture Overview

### New Hybrid Architecture

**Core Principle:** Single coordinating agent with shared state and specialized tool-LLM combinations.

```
┌─────────────────────────────────────────────────────────────┐
│                    Main Coordinating Agent                   │
│                    (Claude Sonnet 4.5)                       │
│                                                              │
│  • Maintains shared state (file cache, plan, context)       │
│  • Coordinates workflow                                     │
│  • Handles human interaction                                │
│  • Makes high-level decisions                               │
└──────────────────┬──────────────────────────────────────────┘
                   │
                   │ Calls specialized tools
                   │
         ┌─────────┴─────────┬──────────────┬────────────┐
         ▼                   ▼              ▼            ▼
    ┌────────┐         ┌──────────┐   ┌─────────┐  ┌────────┐
    │Planning│         │  Coding  │   │Research │  │ Human  │
    │ Tools  │         │  Tools   │   │ Tools   │  │ Tools  │
    └───┬────┘         └────┬─────┘   └────┬────┘  └───┬────┘
        │                   │              │           │
        │ Uses              │ Uses         │ Uses      │ Uses
        ▼                   ▼              ▼           ▼
   ┌─────────┐        ┌──────────┐   ┌────────┐  ┌──────────┐
   │ GPT-5   │        │Claude 4.5│   │ Vector │  │ Frontend │
   │(planner)│        │ (coder)  │   │ Search │  │   API    │
   └─────────┘        └──────────┘   └────────┘  └──────────┘
```

### Shared State Schema

```python
class UnifiedAgentState(BaseModel):
    """
    Single source of truth for entire workflow.
    Persisted via checkpointing, shared across all operations.
    """

    # ===== Request Context =====
    user_id: str
    project_id: str
    chat_session_id: str
    thread_id: str
    original_request: str
    request_type: Literal["simple_edit", "feature", "multi_feature", "prd", "question"]

    # ===== Planning State =====
    plan: Optional[List[Task]]  # None for simple edits
    current_task_index: int = 0
    completed_tasks: List[CompletedTask] = []

    # ===== CRITICAL: File Cache (eliminates re-reads) =====
    file_cache: Dict[str, CachedFile] = {}
    # Structure: {
    #   "src/app/page.tsx": {
    #     "content": "...",
    #     "last_read": datetime,
    #     "hash": "abc123"
    #   }
    # }

    # ===== Project Context Cache =====
    project_structure: Optional[Dict] = None
    package_json: Optional[Dict] = None
    installed_dependencies: List[str] = []

    # ===== Build/Deploy State =====
    pending_build: bool = False
    build_status: Optional[BuildResult] = None
    deploy_status: Optional[DeployResult] = None

    # ===== Human Interaction =====
    pending_question: Optional[UserQuestion] = None
    user_responses: List[UserResponse] = []
    awaiting_approval: bool = False

    # ===== Conversation History =====
    messages: List[BaseMessage] = []
    tool_calls: List[ToolCallRecord] = []

    # ===== Response =====
    final_response: Optional[str] = None
    next_steps: Optional[str] = None
```

### Tool Categories with Specialized LLMs

#### 1. Planning Tools (→ GPT-5)

```python
@tool
async def create_plan(
    user_request: str,
    complexity: Literal["simple", "medium", "complex"],
    config: RunnableConfig
) -> Plan:
    """
    Create implementation plan using specialized planning LLM.

    Internally uses GPT-5 with planning-specific prompt.
    Returns structured plan with tasks, dependencies, estimates.
    """
    state: UnifiedAgentState = config["configurable"]["state"]

    # Use specialized planner LLM
    planner_llm = get_llm("openai/gpt-5", system_prompt=PLANNER_SYSTEM_PROMPT)

    plan = await planner_llm.with_structured_output(Plan).ainvoke({
        "user_request": user_request,
        "complexity": complexity,
        "project_context": {
            "structure": state.project_structure,
            "dependencies": state.installed_dependencies,
            "existing_files": list(state.file_cache.keys()),
        },
        "previous_work": [t.summary for t in state.completed_tasks],
    })

    # Store in shared state
    state.plan = plan.tasks

    return plan
```

**Planning System Prompt:**
```markdown
You are a senior technical architect creating implementation plans.

Given a user request and project context, break it into:
1. Discrete tasks with clear acceptance criteria
2. Dependencies between tasks
3. Estimated complexity (simple/medium/complex)
4. Required tools/integrations

Output structured JSON with task list.
Be concise - 3-10 tasks for most requests.
```

#### 2. Coding Tools (→ Claude Sonnet 4.5)

```python
@tool
async def create_file_with_ai(
    path: str,
    purpose: str,
    requirements: str,
    design_spec: Optional[str] = None,
    config: RunnableConfig
) -> str:
    """
    Create file with AI-generated code.

    Uses specialized coding LLM (Claude) with coding standards.
    Automatically validates against quality checklist.
    """
    state: UnifiedAgentState = config["configurable"]["state"]

    # Use specialized coder LLM
    coder_llm = get_llm("anthropic/claude-sonnet-4.5", system_prompt=CODER_SYSTEM_PROMPT)

    # Get relevant context from cache
    related_files = get_related_files(path, state.file_cache)

    code = await coder_llm.ainvoke({
        "file_path": path,
        "purpose": purpose,
        "requirements": requirements,
        "design_spec": design_spec,
        "related_files": related_files,  # From cache!
        "project_standards": get_coding_standards(),
        "dependencies": state.installed_dependencies,
    })

    # Validate before creating
    validation = validate_code(code, path)
    if not validation.passed:
        # Auto-fix or return error
        code = await auto_fix_code(code, validation.errors, coder_llm)

    # Create file
    repo_manager.create_file(path, code)

    # Update file cache
    state.file_cache[path] = CachedFile(
        content=code,
        last_read=datetime.now(),
        hash=hash_content(code)
    )

    return f"Created {path} ({len(code)} lines)"
```

**Coding System Prompt:**
```markdown
You are an expert Next.js/React developer writing production code.

MANDATORY REQUIREMENTS:
- TypeScript strict mode, no `any` types
- Next.js v15 App Router patterns
- React v19 with server components default
- Tailwind v4 for styling
- shadcn/ui for components
- Full accessibility (WCAG AA)
- Error boundaries and error handling
- Responsive mobile-first design

Code must be ship-ready, no TODOs or placeholders.
```

#### 3. Research Tools (with Caching)

```python
@tool
async def read_file_cached(
    path: str,
    config: RunnableConfig
) -> str:
    """
    Read file with automatic caching.

    Checks state.file_cache first.
    Only reads from disk if not cached or stale.
    """
    state: UnifiedAgentState = config["configurable"]["state"]

    # Check cache first
    if path in state.file_cache:
        cached = state.file_cache[path]

        # Check if cache is fresh (< 5 minutes old)
        if (datetime.now() - cached.last_read).seconds < 300:
            return f"[CACHED] {cached.content}"

    # Not in cache or stale - read from disk
    content = repo_manager.read_file(path)

    # Update cache
    state.file_cache[path] = CachedFile(
        content=content,
        last_read=datetime.now(),
        hash=hash_content(content)
    )

    return content


@tool
async def search_codebase_cached(
    query: str,
    config: RunnableConfig
) -> List[SearchResult]:
    """
    Semantic search with result caching.

    Caches search results in state to avoid duplicate vector queries.
    """
    state: UnifiedAgentState = config["configurable"]["state"]

    # Check if we've done this search recently
    cache_key = f"search:{hash(query)}"
    if cache_key in state.search_cache:
        return state.search_cache[cache_key]

    # Perform vector search
    results = vec_search_file_metadata(
        project_id=state.project_id,
        query=query
    )

    # Cache results
    state.search_cache[cache_key] = results

    # Auto-populate file cache with results
    for result in results[:5]:  # Top 5 results
        if result.file_path not in state.file_cache:
            content = repo_manager.read_file(result.file_path)
            state.file_cache[result.file_path] = CachedFile(
                content=content,
                last_read=datetime.now(),
                hash=hash_content(content)
            )

    return results
```

#### 4. Human Interaction Tools (with Interrupts)

```python
@tool
async def ask_user(
    question: str,
    options: Optional[List[str]] = None,
    context: Optional[str] = None,
    config: RunnableConfig
) -> str:
    """
    Ask user a question and PAUSE execution.

    Uses LangGraph's NodeInterrupt to properly pause.
    Agent will resume when user responds.
    """
    state: UnifiedAgentState = config["configurable"]["state"]

    # Store question in state
    state.pending_question = UserQuestion(
        question=question,
        options=options,
        context=context,
        asked_at=datetime.now()
    )

    # Emit event to frontend
    streamer = config["configurable"]["streamer"]
    streamer.emit_event(StreamEvent(
        type="user_input_required",
        data={
            "question": question,
            "options": options,
            "context": context
        }
    ))

    # PAUSE execution using NodeInterrupt
    raise NodeInterrupt(
        value={
            "type": "user_question",
            "question": question,
            "thread_id": state.thread_id
        }
    )

    # When resumed, user's answer will be in state.user_responses
    # (handled by resume logic)


@tool
async def request_approval(
    plan: List[Task],
    estimated_time: str,
    config: RunnableConfig
) -> bool:
    """
    Show plan to user and request approval before proceeding.

    Pauses execution until user approves/rejects.
    """
    state: UnifiedAgentState = config["configurable"]["state"]

    state.awaiting_approval = True

    streamer = config["configurable"]["streamer"]
    streamer.emit_event(StreamEvent(
        type="approval_required",
        data={
            "plan": [task.dict() for task in plan],
            "estimated_time": estimated_time,
            "thread_id": state.thread_id
        }
    ))

    # Pause for approval
    raise NodeInterrupt(
        value={
            "type": "approval",
            "plan": plan,
            "thread_id": state.thread_id
        }
    )
```

### LangGraph Workflow

```python
def build_developer_graph() -> CompiledGraph:
    """
    Build the main developer workflow graph.

    Key features:
    - Interrupts at key decision points
    - Conditional routing based on request type
    - Shared state throughout
    - Can pause/resume anywhere
    """

    graph = StateGraph(UnifiedAgentState)

    # ===== Nodes =====

    graph.add_node("classify", classify_request_node)
    graph.add_node("create_plan", create_plan_node)
    graph.add_node("approval", request_approval_node)  # INTERRUPT
    graph.add_node("agent", main_agent_node)  # Main ReAct loop
    graph.add_node("build", trigger_build_node)  # INTERRUPT
    graph.add_node("deploy", deploy_changes_node)  # INTERRUPT
    graph.add_node("finish", finish_and_cleanup_node)

    # ===== Edges =====

    graph.add_edge(START, "classify")

    # Route based on request classification
    graph.add_conditional_edges(
        "classify",
        route_by_request_type,
        {
            "question": "finish",  # Just answer, don't code
            "simple_edit": "agent",  # Skip planning
            "feature": "create_plan",
            "multi_feature": "create_plan",
            "prd": "create_plan"
        }
    )

    graph.add_edge("create_plan", "approval")
    graph.add_edge("approval", "agent")

    # After agent completes, decide next step
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "build": "build",
            "deploy": "deploy",
            "finish": "finish",
            "continue": "agent"  # More tasks to do
        }
    )

    # Build can loop back to agent for fixes
    graph.add_conditional_edges(
        "build",
        route_after_build,
        {
            "success": "deploy",
            "failed": "agent",  # Try to fix
            "skip": "finish"  # Non-code changes
        }
    )

    graph.add_edge("deploy", "finish")
    graph.add_edge("finish", END)

    # Compile with interrupts
    return graph.compile(
        checkpointer=SupabaseCheckpointer(),
        interrupt_before=["approval", "build", "deploy"]  # Can pause here
    )
```

### Main Agent Node (ReAct Loop)

```python
async def main_agent_node(state: UnifiedAgentState) -> UnifiedAgentState:
    """
    Main agent ReAct loop.

    This is where the magic happens - single agent with all tools.
    No supervisor/coder split!
    """

    # Build agent with ALL tools
    agent = create_react_agent(
        llm=get_llm("anthropic/claude-sonnet-4.5"),
        tools=[
            # Planning (uses GPT-5 internally)
            create_plan, update_plan,

            # Coding (uses Claude internally)
            create_file_with_ai, edit_file_with_ai, delete_file,

            # Research (with caching)
            read_file_cached, search_codebase_cached, get_project_structure,

            # Dependencies
            install_dependencies, check_dependencies,

            # Database
            create_migration, list_migrations,

            # Human interaction (with interrupts)
            ask_user, show_preview,

            # Task management
            mark_task_complete, finish
        ],
        state_modifier=get_dynamic_prompt  # Prompt based on state
    )

    # Configure with shared state
    config = {
        "configurable": {
            "state": state,
            "repo_manager": RepoManager(state.project_id, state.user_id),
            "streamer": LlmEventStreamer()
        }
    }

    # Run agent with task focus
    current_task = state.plan[state.current_task_index] if state.plan else state.original_request

    try:
        result = await agent.ainvoke(
            {"messages": state.messages + [HumanMessage(current_task)]},
            config=config
        )

        # Update state with result
        state.messages = result["messages"]

    except NodeInterrupt as e:
        # Agent called ask_user or similar - let it propagate
        raise

    return state


def get_dynamic_prompt(state: UnifiedAgentState) -> str:
    """
    Generate prompt based on current state.

    Much simpler than 630-line monstrosity!
    """

    if state.plan:
        # Multi-task mode
        current_task = state.plan[state.current_task_index]
        return f"""You are Cognix, implementing a software project.

Current task ({state.current_task_index + 1}/{len(state.plan)}):
{current_task.description}

Completed tasks: {[t.name for t in state.completed_tasks]}

Files in cache (already read, don't re-read):
{list(state.file_cache.keys())}

Dependencies installed: {state.installed_dependencies}

Use the tools to implement this task. When done, call mark_task_complete().
If you need clarification, call ask_user().
"""
    else:
        # Single request mode
        return f"""You are Cognix, implementing: {state.original_request}

Files in cache: {list(state.file_cache.keys())}
Dependencies: {state.installed_dependencies}

Use tools as needed. Call finish() when complete.
If unsure, call ask_user().
"""
```

---

## Detailed Design

### Component Specifications

#### 1. UnifiedAgentState (State Management)

**File:** `app/agent/unified/state.py`

```python
from datetime import datetime
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field
from langchain_core.messages import BaseMessage

class CachedFile(BaseModel):
    """Represents a cached file in memory"""
    content: str
    last_read: datetime
    hash: str
    size_bytes: int

class Task(BaseModel):
    """A single implementation task"""
    id: str
    description: str  # User-facing description
    instruction: str  # Technical instruction for agent
    type: Literal["ui", "api", "migration", "test", "integration"]
    dependencies: List[str] = []  # Task IDs this depends on
    estimated_complexity: Literal["simple", "medium", "complex"]
    design_spec: Optional[str] = None  # For UI tasks

class CompletedTask(BaseModel):
    """Record of completed work"""
    task_id: str
    name: str
    summary: str
    files_created: List[str]
    files_modified: List[str]
    files_deleted: List[str]
    dependencies_added: List[str]
    completed_at: datetime
    duration_seconds: float

class BuildResult(BaseModel):
    """Build execution result"""
    success: bool
    logs: str
    duration_seconds: float
    commit_sha: Optional[str] = None
    errors: List[str] = []

class UserQuestion(BaseModel):
    """Question waiting for user response"""
    question: str
    options: Optional[List[str]] = None
    context: Optional[str] = None
    asked_at: datetime

class UserResponse(BaseModel):
    """User's response to a question"""
    question: str
    answer: str
    responded_at: datetime

class ToolCallRecord(BaseModel):
    """Record of a tool call for debugging"""
    tool_name: str
    arguments: Dict
    result: str
    timestamp: datetime
    duration_seconds: float

class UnifiedAgentState(BaseModel):
    """
    Unified state for the entire developer workflow.

    This is the single source of truth - shared across all operations.
    Persisted via checkpointing, eliminating context loss.
    """

    # ===== Request Context =====
    user_id: str
    project_id: str
    chat_session_id: str
    thread_id: str
    original_request: str
    request_type: Literal["simple_edit", "feature", "multi_feature", "prd", "question"] = "feature"
    started_at: datetime = Field(default_factory=datetime.now)

    # ===== Planning State =====
    plan: Optional[List[Task]] = None
    current_task_index: int = 0
    completed_tasks: List[CompletedTask] = []

    # ===== CRITICAL: Caches (eliminate re-reads) =====
    file_cache: Dict[str, CachedFile] = Field(default_factory=dict)
    search_cache: Dict[str, List] = Field(default_factory=dict)  # Query hash -> results
    project_structure: Optional[Dict] = None
    package_json: Optional[Dict] = None

    # ===== Dependencies =====
    installed_dependencies: List[str] = Field(default_factory=list)

    # ===== Build/Deploy State =====
    pending_build: bool = False
    build_status: Optional[BuildResult] = None
    deploy_status: Optional[Dict] = None
    skip_build: bool = False  # For non-code changes
    skip_deploy: bool = False  # For preview-only mode

    # ===== Human Interaction =====
    pending_question: Optional[UserQuestion] = None
    user_responses: List[UserResponse] = Field(default_factory=list)
    awaiting_approval: bool = False

    # ===== Conversation History =====
    messages: List[BaseMessage] = Field(default_factory=list)
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)

    # ===== Response =====
    final_response: Optional[str] = None
    next_steps: Optional[str] = None
    completed_at: Optional[datetime] = None

    # ===== Performance Metrics =====
    total_llm_calls: int = 0
    total_file_reads: int = 0
    cache_hits: int = 0
    cache_misses: int = 0


    class Config:
        arbitrary_types_allowed = True
```

#### 2. Request Classifier

**File:** `app/agent/unified/classifier.py`

```python
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.pydantic_v1 import BaseModel, Field
from app.llms.get_llm import get_openrouter_llm

class RequestClassification(BaseModel):
    """Classification of user request"""
    type: Literal["simple_edit", "feature", "multi_feature", "prd", "question"]
    reasoning: str
    estimated_files_to_modify: int
    requires_planning: bool
    requires_database: bool
    requires_integration: bool

CLASSIFIER_PROMPT = """Classify the user's request for a Next.js application.

User request: {request}

Project context:
- Existing files: {file_count}
- Has database: {has_database}
- Framework: Next.js v15, React v19

Classification types:
1. **simple_edit**: Typo fix, small text change, comment addition, README update
   - 1-2 files modified
   - No logic changes
   - No planning needed

2. **feature**: Single feature implementation
   - 3-10 files affected
   - One cohesive feature (e.g., "add login page", "create dashboard")
   - Light planning (can create inline)

3. **multi_feature**: Multiple related features
   - 10-30 files affected
   - 3-5 distinct features requested
   - Needs structured planning

4. **prd**: Complete product requirements document
   - 30+ files affected
   - Full application build
   - Comprehensive planning required

5. **question**: User asking a question, not requesting implementation
   - No code changes
   - Just answer the question

Analyze and classify."""

async def classify_request(
    request: str,
    project_context: Dict
) -> RequestClassification:
    """
    Classify request to determine workflow complexity.

    Uses fast LLM (GPT-4o-mini) for quick classification.
    """

    llm = get_openrouter_llm("openai/gpt-4o-mini")

    prompt = ChatPromptTemplate.from_template(CLASSIFIER_PROMPT)

    chain = prompt | llm.with_structured_output(RequestClassification)

    classification = await chain.ainvoke({
        "request": request,
        "file_count": len(project_context.get("files", [])),
        "has_database": project_context.get("has_supabase", False)
    })

    return classification
```

#### 3. Planning Tool with Specialized LLM

**File:** `app/agent/unified/tools/planning.py`

```python
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from app.agent.unified.state import UnifiedAgentState, Task
from app.llms.get_llm import get_openrouter_llm

PLANNER_SYSTEM_PROMPT = """You are a senior technical architect for Next.js applications.

Given a user request and project context, create an implementation plan.

Break the work into discrete tasks following these principles:

1. **Atomic tasks**: Each task is one cohesive unit
   - Create component
   - Implement API route
   - Create database migration
   - Write tests

2. **Clear dependencies**: Mark which tasks depend on others
   - Migration must come before API route
   - API route must come before UI component

3. **Proper ordering**: Logical sequence
   - Backend before frontend
   - Core components before features
   - Tests after implementation

4. **Accurate estimation**: simple/medium/complex per task

5. **Design specifications**: Include UI/UX guidance for frontend tasks

Output: List of 3-15 tasks with dependencies."""

@tool
async def create_plan(
    user_request: str,
    complexity: Literal["feature", "multi_feature", "prd"],
    config: RunnableConfig
) -> str:
    """
    Create implementation plan using specialized planning LLM.

    Uses GPT-5 for strategic thinking.
    Returns structured task list with dependencies.
    """

    state: UnifiedAgentState = config["configurable"]["state"]

    # Use specialized planner LLM
    planner_llm = get_openrouter_llm(
        model="openai/gpt-5",
        system_prompt=PLANNER_SYSTEM_PROMPT
    )

    # Build rich context from state caches
    context = {
        "user_request": user_request,
        "project_structure": state.project_structure,
        "existing_files": list(state.file_cache.keys()),
        "dependencies": state.installed_dependencies,
        "completed_work": [t.summary for t in state.completed_tasks],
        "has_database": "supabase" in state.installed_dependencies,
    }

    # Get structured plan
    class PlanOutput(BaseModel):
        tasks: List[Task]
        total_estimated_time: str

    plan_output = await planner_llm.with_structured_output(PlanOutput).ainvoke(context)

    # Store in state
    state.plan = plan_output.tasks
    state.total_llm_calls += 1

    return f"Created plan with {len(plan_output.tasks)} tasks. Estimated time: {plan_output.total_estimated_time}"
```

#### 4. Coding Tools with Specialized LLM

**File:** `app/agent/unified/tools/coding.py`

```python
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from app.agent.unified.state import UnifiedAgentState, CachedFile
from app.llms.get_llm import get_openrouter_llm
import hashlib

CODER_SYSTEM_PROMPT = """You are an expert Next.js/React developer writing production code.

MANDATORY REQUIREMENTS:
- Next.js v15 App Router (src/app/*)
- React v19 (server components default, "use client" for interactive)
- TypeScript strict mode (no `any` types)
- Tailwind CSS v4 for styling
- shadcn/ui components
- WCAG AA accessibility
- Mobile-first responsive design
- Comprehensive error handling
- Loading/error/empty states for UI

CODE QUALITY:
- No TODOs or placeholders
- Proper TypeScript interfaces
- React Query for data fetching
- Zod for validation
- Proper error boundaries

Output complete, ship-ready code."""

@tool
async def create_file_with_ai(
    path: str,
    purpose: str,
    requirements: str,
    design_spec: Optional[str] = None,
    config: RunnableConfig
) -> str:
    """
    Create file with AI-generated high-quality code.

    Uses Claude Sonnet 4.5 for code generation.
    Automatically validates and caches result.
    """

    state: UnifiedAgentState = config["configurable"]["state"]
    repo_manager = config["configurable"]["repo_manager"]

    # Get coder LLM
    coder_llm = get_openrouter_llm(
        model="anthropic/claude-sonnet-4.5",
        system_prompt=CODER_SYSTEM_PROMPT
    )

    # Build context from cache
    related_files = _get_related_files_from_cache(path, state.file_cache)

    # Generate code
    code = await coder_llm.ainvoke({
        "file_path": path,
        "purpose": purpose,
        "requirements": requirements,
        "design_spec": design_spec or "Modern, professional design",
        "related_files": related_files,
        "dependencies": state.installed_dependencies,
    })

    state.total_llm_calls += 1

    # Validate
    validation_errors = _validate_code(code, path)
    if validation_errors:
        # Try auto-fix
        code = await _auto_fix_code(code, validation_errors, coder_llm)
        state.total_llm_calls += 1

    # Create file
    repo_manager.create_file(path, code)

    # Update cache
    state.file_cache[path] = CachedFile(
        content=code,
        last_read=datetime.now(),
        hash=hashlib.md5(code.encode()).hexdigest(),
        size_bytes=len(code.encode())
    )

    return f"Created {path} ({len(code.split(chr(10)))} lines, {len(code.encode())} bytes)"


def _get_related_files_from_cache(
    target_path: str,
    file_cache: Dict[str, CachedFile]
) -> Dict[str, str]:
    """
    Get related files from cache (no disk I/O!).

    Uses smart heuristics:
    - Same directory
    - Similar names
    - Common imports
    """

    related = {}
    target_dir = os.path.dirname(target_path)
    target_name = os.path.basename(target_path)

    for path, cached_file in file_cache.items():
        # Same directory
        if os.path.dirname(path) == target_dir:
            related[path] = cached_file.content

        # Similar naming (components, tests)
        elif _are_related_names(target_name, os.path.basename(path)):
            related[path] = cached_file.content

        # Stop at 5 files to keep context manageable
        if len(related) >= 5:
            break

    return related


@tool
async def edit_file_with_ai(
    path: str,
    edit_description: str,
    config: RunnableConfig
) -> str:
    """
    Edit file with AI assistance.

    Uses cached version (no re-read!).
    For complex edits, uses Claude to generate changes.
    """

    state: UnifiedAgentState = config["configurable"]["state"]
    repo_manager = config["configurable"]["repo_manager"]

    # Get from cache
    if path not in state.file_cache:
        # Not in cache - read and cache
        content = repo_manager.read_file(path)
        state.file_cache[path] = CachedFile(
            content=content,
            last_read=datetime.now(),
            hash=hashlib.md5(content.encode()).hexdigest(),
            size_bytes=len(content.encode())
        )
        state.cache_misses += 1
    else:
        state.cache_hits += 1

    current_content = state.file_cache[path].content

    # Simple edits: use direct string replacement
    if _is_simple_edit(edit_description):
        new_content = _apply_simple_edit(current_content, edit_description)
    else:
        # Complex edit: use AI
        coder_llm = get_openrouter_llm(
            model="anthropic/claude-sonnet-4.5",
            system_prompt=CODER_SYSTEM_PROMPT
        )

        new_content = await coder_llm.ainvoke({
            "task": "edit_file",
            "file_path": path,
            "current_content": current_content,
            "edit_description": edit_description,
        })

        state.total_llm_calls += 1

    # Apply edit
    repo_manager.edit_file(path, current_content, new_content)

    # Update cache
    state.file_cache[path] = CachedFile(
        content=new_content,
        last_read=datetime.now(),
        hash=hashlib.md5(new_content.encode()).hexdigest(),
        size_bytes=len(new_content.encode())
    )

    return f"Edited {path}"
```

#### 5. Research Tools with Caching

**File:** `app/agent/unified/tools/research.py`

```python
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from app.agent.unified.state import UnifiedAgentState, CachedFile
from datetime import datetime, timedelta
import hashlib

@tool
async def read_file_cached(
    path: str,
    config: RunnableConfig
) -> str:
    """
    Read file with automatic caching.

    Checks state.file_cache first.
    Only hits disk if not cached or stale.

    This is THE KEY to performance improvement - eliminates duplicate reads.
    """

    state: UnifiedAgentState = config["configurable"]["state"]
    repo_manager = config["configurable"]["repo_manager"]

    # Check cache
    if path in state.file_cache:
        cached = state.file_cache[path]

        # Check freshness (5 minute TTL)
        if datetime.now() - cached.last_read < timedelta(minutes=5):
            state.cache_hits += 1
            return f"[FROM CACHE]\n{cached.content}"

    # Cache miss - read from disk
    state.cache_misses += 1
    state.total_file_reads += 1

    content = repo_manager.read_file(path)

    # Update cache
    state.file_cache[path] = CachedFile(
        content=content,
        last_read=datetime.now(),
        hash=hashlib.md5(content.encode()).hexdigest(),
        size_bytes=len(content.encode())
    )

    return content


@tool
async def search_codebase_cached(
    query: str,
    config: RunnableConfig
) -> str:
    """
    Semantic codebase search with result caching.

    Caches both search results AND auto-populates file cache.
    """

    state: UnifiedAgentState = config["configurable"]["state"]

    # Check search cache
    cache_key = f"search:{hashlib.md5(query.encode()).hexdigest()}"

    if cache_key in state.search_cache:
        results = state.search_cache[cache_key]
        return f"[FROM CACHE] Found {len(results)} results for: {query}"

    # Perform vector search
    from app.services.pinecone.vector import vec_search_file_metadata

    results = vec_search_file_metadata(
        project_id=state.project_id,
        user_id=state.user_id,
        query=query,
        top_k=10
    )

    # Cache search results
    state.search_cache[cache_key] = results

    # BONUS: Auto-populate file cache with top results
    repo_manager = config["configurable"]["repo_manager"]

    for result in results[:5]:  # Top 5 results
        if result["file_path"] not in state.file_cache:
            content = repo_manager.read_file(result["file_path"])
            state.file_cache[result["file_path"]] = CachedFile(
                content=content,
                last_read=datetime.now(),
                hash=hashlib.md5(content.encode()).hexdigest(),
                size_bytes=len(content.encode())
            )

    # Format results
    formatted = "\n".join([
        f"- {r['file_path']} (score: {r['score']:.2f})"
        for r in results[:10]
    ])

    return f"Found {len(results)} results for '{query}':\n{formatted}\n\nTop 5 files added to cache for quick reading."


@tool
async def get_project_structure_cached(
    config: RunnableConfig
) -> str:
    """
    Get project structure with caching.

    Only scans directory tree once per session.
    """

    state: UnifiedAgentState = config["configurable"]["state"]

    if state.project_structure:
        return f"[FROM CACHE]\n{json.dumps(state.project_structure, indent=2)}"

    repo_manager = config["configurable"]["repo_manager"]

    structure = repo_manager.get_project_structure()

    # Cache it
    state.project_structure = structure

    return json.dumps(structure, indent=2)
```

#### 6. Human Interaction Tools with Interrupts

**File:** `app/agent/unified/tools/human.py`

```python
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from app.agent.unified.state import UnifiedAgentState, UserQuestion
from app.util.llm_event_streamer import StreamEvent

@tool
async def ask_user(
    question: str,
    options: Optional[List[str]] = None,
    context: Optional[str] = None,
    config: RunnableConfig
) -> str:
    """
    Ask user a question and PAUSE execution.

    Uses LangGraph's interrupt() to properly pause.
    Execution resumes when user responds via /stream?resume=true

    Example:
        answer = ask_user(
            "Should I use OAuth or email/password auth?",
            options=["OAuth (Google, GitHub)", "Email/password", "Magic link"]
        )
    """

    state: UnifiedAgentState = config["configurable"]["state"]
    streamer = config["configurable"]["streamer"]

    # Store question in state
    state.pending_question = UserQuestion(
        question=question,
        options=options,
        context=context,
        asked_at=datetime.now()
    )

    # Emit event to frontend
    streamer.emit_event(StreamEvent(
        type="user_input_required",
        data={
            "question": question,
            "options": options,
            "context": context,
            "thread_id": state.thread_id
        }
    ))

    # PAUSE execution
    # LangGraph will save checkpoint here and return control
    user_response = interrupt({
        "type": "user_question",
        "question": question,
        "options": options
    })

    # When resumed, user_response contains the answer
    # (passed via Command when resuming)

    # Record response
    state.user_responses.append(UserResponse(
        question=question,
        answer=user_response,
        responded_at=datetime.now()
    ))

    state.pending_question = None

    return user_response


@tool
async def request_approval(
    plan_summary: str,
    estimated_time: str,
    config: RunnableConfig
) -> bool:
    """
    Show implementation plan and request user approval.

    Pauses until user approves/rejects.
    Returns True if approved, False if rejected.
    """

    state: UnifiedAgentState = config["configurable"]["state"]
    streamer = config["configurable"]["streamer"]

    state.awaiting_approval = True

    # Emit approval request
    streamer.emit_event(StreamEvent(
        type="approval_required",
        data={
            "plan": [task.dict() for task in state.plan] if state.plan else [],
            "summary": plan_summary,
            "estimated_time": estimated_time,
            "thread_id": state.thread_id
        }
    ))

    # Pause for approval
    approved = interrupt({
        "type": "approval",
        "plan_summary": plan_summary
    })

    state.awaiting_approval = False

    return approved


@tool
async def show_preview(
    description: str,
    files_changed: List[str],
    config: RunnableConfig
) -> str:
    """
    Show preview of changes to user.

    Non-blocking - just emits event, doesn't pause.
    """

    state: UnifiedAgentState = config["configurable"]["state"]
    streamer = config["configurable"]["streamer"]

    streamer.emit_event(StreamEvent(
        type="preview",
        data={
            "description": description,
            "files_changed": files_changed,
            "thread_id": state.thread_id
        }
    ))

    return f"Sent preview to user: {description}"
```

#### 7. Task Management Tools

**File:** `app/agent/unified/tools/tasks.py`

```python
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, END
from app.agent.unified.state import UnifiedAgentState, CompletedTask

@tool
async def mark_task_complete(
    summary: str,
    files_created: List[str] = [],
    files_modified: List[str] = [],
    files_deleted: List[str] = [],
    dependencies_added: List[str] = [],
    config: RunnableConfig
) -> str:
    """
    Mark current task as complete and move to next.

    Does NOT terminate execution - just records completion.
    Agent will continue to next task.
    """

    state: UnifiedAgentState = config["configurable"]["state"]

    if not state.plan:
        return "No active plan - use finish() instead"

    current_task = state.plan[state.current_task_index]

    # Record completion
    completed = CompletedTask(
        task_id=current_task.id,
        name=current_task.description,
        summary=summary,
        files_created=files_created,
        files_modified=files_modified,
        files_deleted=files_deleted,
        dependencies_added=dependencies_added,
        completed_at=datetime.now(),
        duration_seconds=(datetime.now() - state.started_at).total_seconds()
    )

    state.completed_tasks.append(completed)
    state.current_task_index += 1

    # Emit progress
    streamer = config["configurable"]["streamer"]
    streamer.emit_event(StreamEvent(
        type="task_complete",
        data={
            "task": current_task.dict(),
            "summary": summary,
            "progress": f"{state.current_task_index}/{len(state.plan)}"
        }
    ))

    if state.current_task_index >= len(state.plan):
        return "All tasks complete! Call finish() to wrap up."

    next_task = state.plan[state.current_task_index]
    return f"Task complete. Moving to task {state.current_task_index + 1}/{len(state.plan)}: {next_task.description}"


@tool
async def finish(
    summary: str,
    next_steps: Optional[str] = None,
    config: RunnableConfig
) -> Command:
    """
    Mark all work complete and terminate gracefully.

    Returns Command to end graph execution.
    This is the PROPER way to terminate (not final_answer hack).
    """

    state: UnifiedAgentState = config["configurable"]["state"]

    state.final_response = summary
    state.next_steps = next_steps
    state.completed_at = datetime.now()

    # Emit completion event
    streamer = config["configurable"]["streamer"]
    streamer.emit_event(StreamEvent(
        type="final_response",
        data={
            "summary": summary,
            "next_steps": next_steps,
            "completed_tasks": len(state.completed_tasks),
            "files_in_cache": len(state.file_cache),
            "total_llm_calls": state.total_llm_calls,
            "cache_hit_rate": state.cache_hits / (state.cache_hits + state.cache_misses) if state.cache_hits + state.cache_misses > 0 else 0
        }
    ))

    # Return Command to end execution
    return Command(
        goto=END,
        update={
            "final_response": summary,
            "next_steps": next_steps,
            "completed_at": datetime.now()
        }
    )
```

---

## Implementation Phases

### Phase 1: Foundation (Week 1)

**Objective:** Build core state management and caching infrastructure

**Tasks:**

1. **Create State Schema** (Day 1)
   - [ ] Implement `UnifiedAgentState` in `app/agent/unified/state.py`
   - [ ] Add all Pydantic models (Task, CompletedTask, CachedFile, etc.)
   - [ ] Write unit tests for state serialization
   - [ ] Ensure compatibility with SupabaseCheckpointer

2. **Implement File Caching** (Day 2)
   - [ ] Create `read_file_cached` tool
   - [ ] Create `search_codebase_cached` tool
   - [ ] Implement cache invalidation logic (TTL, file changes)
   - [ ] Add cache hit/miss metrics tracking
   - [ ] Write tests for cache behavior

3. **Build Request Classifier** (Day 2-3)
   - [ ] Implement `classify_request()` function
   - [ ] Create classification prompt
   - [ ] Test on sample requests
   - [ ] Add classification metrics

4. **Setup Tool Infrastructure** (Day 3-4)
   - [ ] Create tool directory structure: `app/agent/unified/tools/`
   - [ ] Implement tool runtime config pattern
   - [ ] Create tool testing framework
   - [ ] Ensure tools can access state properly

5. **Testing & Validation** (Day 4-5)
   - [ ] Unit tests for all state models
   - [ ] Integration tests for caching
   - [ ] Performance benchmarks (cache hit rates)
   - [ ] Documentation for state schema

**Deliverables:**
- ✅ Working `UnifiedAgentState` with serialization
- ✅ File caching system with 80%+ hit rate
- ✅ Request classifier with 90%+ accuracy
- ✅ Tool infrastructure ready for Phase 2

**Success Criteria:**
- State can be saved/loaded via checkpointer
- File caching reduces read operations by 70%+
- Request classification completes in <500ms

---

### Phase 2: Core Tools (Week 2)

**Objective:** Implement all tools with specialized LLMs

**Tasks:**

1. **Planning Tools** (Day 1-2)
   - [ ] Implement `create_plan` with GPT-5
   - [ ] Implement `update_plan`
   - [ ] Create planning system prompt
   - [ ] Test plan quality on sample requests
   - [ ] Add plan validation logic

2. **Coding Tools** (Day 2-4)
   - [ ] Implement `create_file_with_ai` with Claude 4.5
   - [ ] Implement `edit_file_with_ai`
   - [ ] Implement `delete_file`
   - [ ] Create coding system prompt
   - [ ] Implement code validation
   - [ ] Add auto-fix capability
   - [ ] Test code quality

3. **Research Tools** (Day 4-5)
   - [ ] Finalize `read_file_cached` (from Phase 1)
   - [ ] Finalize `search_codebase_cached`
   - [ ] Implement `get_project_structure_cached`
   - [ ] Implement `search_files`, `search_content`
   - [ ] Add related file discovery logic

4. **Dependency Tools** (Day 5)
   - [ ] Implement `install_dependencies`
   - [ ] Implement `check_dependencies`
   - [ ] Track installed deps in state

5. **Database Tools** (Day 5)
   - [ ] Implement `create_migration`
   - [ ] Implement `list_migrations`
   - [ ] Integrate with existing Supabase tools

**Deliverables:**
- ✅ 15+ tools all using specialized LLMs
- ✅ All tools share state (no context loss)
- ✅ Code quality validation in place
- ✅ Comprehensive tool tests

**Success Criteria:**
- Tools access cached files (no duplicate reads)
- Generated code passes quality checks
- Planning produces actionable task lists

---

### Phase 3: Human-in-the-Loop (Week 2-3)

**Objective:** Implement pause/resume and user interaction

**Tasks:**

1. **Interrupt Infrastructure** (Day 1-2)
   - [ ] Implement `ask_user` tool with `interrupt()`
   - [ ] Implement `request_approval` tool
   - [ ] Implement `show_preview` tool
   - [ ] Test interrupt/resume flow locally

2. **Checkpointer Updates** (Day 2-3)
   - [ ] Update `SupabaseCheckpointer` for interrupts
   - [ ] Add support for interrupt payloads
   - [ ] Implement resume logic
   - [ ] Test checkpoint save/restore with interrupts

3. **API Updates** (Day 3-4)
   - [ ] Update `/api/builder-agent/stream` for resume
   - [ ] Add `/api/builder-agent/resume` endpoint
   - [ ] Handle user responses in request
   - [ ] Add interrupt event streaming

4. **Frontend Integration** (Day 4-5)
   - [ ] Build UI for user questions
   - [ ] Build UI for plan approval
   - [ ] Implement resume API calls
   - [ ] Test end-to-end pause/resume

**Deliverables:**
- ✅ Working pause/resume functionality
- ✅ User can answer questions mid-execution
- ✅ Plan approval before implementation
- ✅ Frontend components for interactions

**Success Criteria:**
- Agent can pause at any point
- User responses properly resume execution
- No data loss during pause/resume
- Interrupts complete in <1s

---

### Phase 4: Graph & Main Agent (Week 3)

**Objective:** Build LangGraph workflow and main agent node

**Tasks:**

1. **Graph Structure** (Day 1-2)
   - [ ] Implement `build_developer_graph()`
   - [ ] Add all nodes (classify, plan, agent, build, deploy, finish)
   - [ ] Add conditional routing
   - [ ] Add interrupt points
   - [ ] Test graph compilation

2. **Main Agent Node** (Day 2-4)
   - [ ] Implement `main_agent_node()` with ReAct loop
   - [ ] Implement `get_dynamic_prompt()` based on state
   - [ ] Configure agent with all tools
   - [ ] Add tool call streaming
   - [ ] Test agent execution

3. **Routing Logic** (Day 4)
   - [ ] Implement `route_by_request_type()`
   - [ ] Implement `route_after_agent()`
   - [ ] Implement `route_after_build()`
   - [ ] Test all routing paths

4. **Node Implementations** (Day 4-5)
   - [ ] Implement `classify_request_node()`
   - [ ] Implement `create_plan_node()`
   - [ ] Implement `request_approval_node()`
   - [ ] Implement `finish_and_cleanup_node()`

5. **Testing** (Day 5)
   - [ ] End-to-end workflow tests
   - [ ] Test all routing paths
   - [ ] Test state persistence across nodes
   - [ ] Performance benchmarks

**Deliverables:**
- ✅ Complete LangGraph workflow
- ✅ Working main agent with all tools
- ✅ Proper routing and interrupts
- ✅ Clean termination via Command

**Success Criteria:**
- Simple edits complete in <1 min
- Features complete in <5 min
- Agent doesn't get stuck in loops
- Proper termination every time

---

### Phase 5: Build & Deploy Integration (Week 3-4)

**Objective:** Integrate with build/deploy pipeline (async)

**Tasks:**

1. **Async Build Pattern** (Day 1-2)
   - [ ] Implement `request_build` tool with interrupt
   - [ ] Create build trigger endpoint
   - [ ] Implement build status polling
   - [ ] Add build completion webhook
   - [ ] Test async build flow

2. **Build Node** (Day 2-3)
   - [ ] Implement `trigger_build_node()`
   - [ ] Add build interrupt logic
   - [ ] Implement resume after build
   - [ ] Add build retry logic (with agent fix)
   - [ ] Test build failures

3. **Deploy Node** (Day 3)
   - [ ] Implement `deploy_changes_node()`
   - [ ] Add deploy interrupt (optional)
   - [ ] Integrate with existing deploy logic
   - [ ] Test deployment flow

4. **Skip Logic** (Day 4)
   - [ ] Implement `skip_build` for non-code changes
   - [ ] Implement `skip_deploy` for preview mode
   - [ ] Add smart detection (only docs changed?)
   - [ ] Test skip paths

5. **Testing** (Day 4-5)
   - [ ] Test full workflow with build
   - [ ] Test build failures and retries
   - [ ] Test async build resume
   - [ ] Performance benchmarks

**Deliverables:**
- ✅ Non-blocking async builds
- ✅ Agent can continue while building
- ✅ Build failures trigger agent fixes
- ✅ Smart skip logic for docs/comments

**Success Criteria:**
- Builds don't block agent execution
- Build time doesn't count toward agent latency
- Failed builds properly resume with fixes

---

### Phase 6: Migration & Rollout (Week 4)

**Objective:** Migrate from old system and release

**Tasks:**

1. **Parallel Deployment** (Day 1-2)
   - [ ] Create `/api/builder-agent-v2` endpoint
   - [ ] Keep old endpoint running
   - [ ] Add feature flag for v2
   - [ ] Implement analytics for both

2. **Data Migration** (Day 2)
   - [ ] Migrate existing threads to new schema (if needed)
   - [ ] Update database schema for new state
   - [ ] Create migration scripts

3. **Testing** (Day 2-4)
   - [ ] Internal testing with real projects
   - [ ] Beta testing with select users
   - [ ] Load testing
   - [ ] Performance comparison (old vs new)

4. **Gradual Rollout** (Day 4-5)
   - [ ] 10% traffic to v2
   - [ ] Monitor metrics
   - [ ] 50% traffic to v2
   - [ ] 100% traffic to v2
   - [ ] Deprecate v1

5. **Cleanup** (Day 5)
   - [ ] Remove old supervisor/planner/coder code
   - [ ] Remove old endpoints
   - [ ] Update documentation
   - [ ] Archive old code

**Deliverables:**
- ✅ New system in production
- ✅ Old system deprecated
- ✅ Clean codebase
- ✅ Updated documentation

**Success Criteria:**
- No regressions in quality
- 5-10x performance improvement measured
- <1% error rate
- Positive user feedback

---

### Phase 7: Optimization & Polish (Week 5+)

**Objective:** Fine-tune and optimize based on production data

**Tasks:**

1. **Prompt Optimization** (Ongoing)
   - [ ] Analyze agent behavior in production
   - [ ] Refine prompts based on failures
   - [ ] A/B test prompt variations
   - [ ] Reduce unnecessary tool calls

2. **Caching Optimization** (Week 5)
   - [ ] Analyze cache hit rates
   - [ ] Tune TTL values
   - [ ] Implement smart prefetching
   - [ ] Add cache warmup for common patterns

3. **Model Optimization** (Week 5)
   - [ ] Test different model combinations
   - [ ] Optimize cost vs quality
   - [ ] Consider Claude Sonnet 4.5 for planning
   - [ ] Benchmark latency per model

4. **Build Optimization** (Week 6)
   - [ ] Implement incremental builds
   - [ ] Add build caching (node_modules)
   - [ ] Optimize Docker layer caching
   - [ ] Consider WebContainers

5. **Parallel Execution** (Week 6)
   - [ ] Identify independent tasks
   - [ ] Implement parallel tool calls
   - [ ] Add multi-coder support
   - [ ] Test parallel execution

**Deliverables:**
- ✅ Further performance improvements
- ✅ Cost optimization
- ✅ Enhanced user experience
- ✅ Production-ready system

**Success Criteria:**
- 90%+ cache hit rate
- <$0.10 per request average
- User satisfaction score >4.5/5
- Competitive with Lovable

---

## Migration Strategy

### Dual-Mode Deployment

**Approach:** Run both old and new systems in parallel during transition

```python
# app/api/builder_agent.py

@router.post("/stream")
async def stream_builder_agent(request: BuilderAgentRequest):
    """
    Main endpoint - routes to v1 or v2 based on feature flag
    """

    # Check feature flag (per user or percentage rollout)
    use_v2 = await should_use_v2(request.user_id)

    if use_v2:
        return await stream_builder_agent_v2(request)
    else:
        return await stream_builder_agent_v1(request)


@router.post("/v2/stream")
async def stream_builder_agent_v2(request: BuilderAgentRequest):
    """
    New unified agent system
    """
    from app.agent.unified import UnifiedDeveloperAgent

    # Use new system
    agent = UnifiedDeveloperAgent(...)
    return StreamingResponse(agent.stream(request))


@router.post("/v1/stream")
async def stream_builder_agent_v1(request: BuilderAgentRequest):
    """
    Old supervisor/planner/coder system (deprecated)
    """
    # Keep old code working during migration
    from app.agent.developer import DeveloperAgentGraph

    agent = DeveloperAgentGraph(...)
    return StreamingResponse(agent.stream(request))
```

### Feature Flag Strategy

```python
# app/feature_flags.py

async def should_use_v2(user_id: str) -> bool:
    """
    Determine if user should use v2 agent

    Rollout strategy:
    - Week 1: Internal team only
    - Week 2: 10% of users
    - Week 3: 50% of users
    - Week 4: 100% of users
    """

    # Check database for user override
    override = await get_user_feature_flag(user_id, "agent_v2")
    if override is not None:
        return override

    # Check global rollout percentage
    rollout_pct = await get_rollout_percentage("agent_v2")

    # Deterministic: hash user_id to get consistent experience
    user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
    return (user_hash % 100) < rollout_pct
```

### Monitoring & Comparison

```python
# app/monitoring/agent_metrics.py

class AgentMetrics:
    """
    Track metrics for both v1 and v2 to compare
    """

    @staticmethod
    async def record_request(
        version: Literal["v1", "v2"],
        user_id: str,
        request_type: str,
        duration_seconds: float,
        llm_calls: int,
        file_reads: int,
        success: bool,
        error: Optional[str] = None
    ):
        """Record request metrics"""

        await db.insert("agent_metrics", {
            "version": version,
            "user_id": user_id,
            "request_type": request_type,
            "duration_seconds": duration_seconds,
            "llm_calls": llm_calls,
            "file_reads": file_reads,
            "success": success,
            "error": error,
            "timestamp": datetime.now()
        })

    @staticmethod
    async def get_comparison() -> Dict:
        """
        Compare v1 vs v2 performance
        """

        v1_metrics = await db.query("""
            SELECT
                AVG(duration_seconds) as avg_duration,
                AVG(llm_calls) as avg_llm_calls,
                AVG(file_reads) as avg_file_reads,
                COUNT(*) as total_requests,
                SUM(CASE WHEN success THEN 1 ELSE 0 END)::float / COUNT(*) as success_rate
            FROM agent_metrics
            WHERE version = 'v1'
            AND timestamp > NOW() - INTERVAL '7 days'
        """)

        v2_metrics = await db.query("""
            SELECT ... FROM agent_metrics WHERE version = 'v2' ...
        """)

        return {
            "v1": v1_metrics,
            "v2": v2_metrics,
            "improvement": {
                "duration": (v1_metrics["avg_duration"] - v2_metrics["avg_duration"]) / v1_metrics["avg_duration"],
                "llm_calls": (v1_metrics["avg_llm_calls"] - v2_metrics["avg_llm_calls"]) / v1_metrics["avg_llm_calls"],
                "file_reads": (v1_metrics["avg_file_reads"] - v2_metrics["avg_file_reads"]) / v1_metrics["avg_file_reads"],
            }
        }
```

### Rollback Plan

```python
# In case v2 has issues

@router.post("/admin/rollback-v2")
async def rollback_v2(admin_key: str):
    """
    Emergency rollback to v1
    """

    if not verify_admin_key(admin_key):
        raise HTTPException(403)

    # Set rollout to 0%
    await set_rollout_percentage("agent_v2", 0)

    # Clear user overrides
    await clear_all_overrides("agent_v2")

    return {"message": "Rolled back to v1 for all users"}
```

---

## Testing Plan

### Unit Tests

```python
# tests/agent/unified/test_state.py

def test_state_serialization():
    """State should serialize/deserialize correctly"""
    state = UnifiedAgentState(
        user_id="user123",
        project_id="proj456",
        chat_session_id="chat789",
        thread_id="thread000",
        original_request="Add login page"
    )

    # Add to cache
    state.file_cache["test.ts"] = CachedFile(
        content="const x = 1",
        last_read=datetime.now(),
        hash="abc123",
        size_bytes=11
    )

    # Serialize
    serialized = state.dict()

    # Deserialize
    restored = UnifiedAgentState(**serialized)

    assert restored.user_id == state.user_id
    assert "test.ts" in restored.file_cache


# tests/agent/unified/test_caching.py

@pytest.mark.asyncio
async def test_file_cache_hit():
    """Cached files should not trigger disk read"""

    state = UnifiedAgentState(...)

    # Prime cache
    state.file_cache["src/app/page.tsx"] = CachedFile(
        content="export default function Page() {}",
        last_read=datetime.now(),
        hash="xyz",
        size_bytes=32
    )

    config = {"configurable": {"state": state, "repo_manager": mock_repo}}

    # Read from cache
    result = await read_file_cached("src/app/page.tsx", config)

    # Should have cache hit
    assert state.cache_hits == 1
    assert state.cache_misses == 0

    # Repo manager should NOT be called
    mock_repo.read_file.assert_not_called()


# tests/agent/unified/test_tools.py

@pytest.mark.asyncio
async def test_create_plan_uses_gpt5():
    """create_plan should use GPT-5"""

    with patch('app.llms.get_llm') as mock_get_llm:
        mock_llm = AsyncMock()
        mock_llm.with_structured_output.return_value.ainvoke = AsyncMock(
            return_value=PlanOutput(tasks=[...], total_estimated_time="10 min")
        )
        mock_get_llm.return_value = mock_llm

        await create_plan("Build auth system", "feature", config)

        # Verify GPT-5 was requested
        mock_get_llm.assert_called_with("openai/gpt-5", system_prompt=PLANNER_SYSTEM_PROMPT)
```

### Integration Tests

```python
# tests/agent/unified/test_workflow.py

@pytest.mark.asyncio
async def test_simple_edit_workflow():
    """Simple edit should skip planning and go straight to implementation"""

    graph = build_developer_graph()

    initial_state = UnifiedAgentState(
        user_id="test",
        project_id="test",
        chat_session_id="test",
        thread_id="test",
        original_request="Fix typo in README"
    )

    final_state = await graph.ainvoke(
        initial_state,
        config={"configurable": {"thread_id": "test"}}
    )

    # Should classify as simple_edit
    assert final_state["request_type"] == "simple_edit"

    # Should NOT create plan
    assert final_state["plan"] is None

    # Should have final response
    assert final_state["final_response"] is not None

    # Should complete quickly (< 60 seconds)
    duration = (final_state["completed_at"] - final_state["started_at"]).total_seconds()
    assert duration < 60


@pytest.mark.asyncio
async def test_feature_workflow_with_approval():
    """Feature request should create plan and request approval"""

    graph = build_developer_graph()

    initial_state = UnifiedAgentState(
        user_id="test",
        project_id="test",
        chat_session_id="test",
        thread_id="test",
        original_request="Add user authentication"
    )

    # Run until first interrupt (approval)
    result = await graph.ainvoke(initial_state)

    # Should be interrupted at approval node
    assert result["__interrupt__"] is not None
    assert result["__interrupt__"]["type"] == "approval"

    # Should have plan
    assert result["plan"] is not None
    assert len(result["plan"]) > 0

    # Resume with approval
    approved_state = await graph.ainvoke(
        None,  # Resume from checkpoint
        config={
            "configurable": {
                "thread_id": "test",
                "resume": True,
                "user_response": {"approved": True}
            }
        }
    )

    # Should continue to implementation
    assert approved_state["final_response"] is not None
```

### End-to-End Tests

```python
# tests/agent/e2e/test_real_requests.py

@pytest.mark.e2e
@pytest.mark.asyncio
async def test_create_login_page():
    """E2E: Create a login page from scratch"""

    # Setup real project
    project = await create_test_project()

    # Make request
    request = BuilderAgentRequest(
        user_id=project.user_id,
        project_id=project.id,
        chat_session_id=project.chat_session_id,
        message="Create a login page with email/password auth"
    )

    # Stream response
    events = []
    async for event in stream_developer_agent(request):
        events.append(event)

    # Verify events
    assert any(e["type"] == "status_update" for e in events)
    assert any(e["type"] == "final_response" for e in events)

    # Verify files created
    repo = RepoManager(project.id, project.user_id)
    assert repo.file_exists("src/app/auth/login/page.tsx")
    assert repo.file_exists("src/app/api/auth/login/route.ts")

    # Verify code quality
    login_page = repo.read_file("src/app/auth/login/page.tsx")
    assert '"use client"' in login_page
    assert 'shadcn' in login_page or 'Button' in login_page

    # Cleanup
    await cleanup_test_project(project)


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_pause_and_resume():
    """E2E: Agent can pause for user input and resume"""

    project = await create_test_project()

    # Request that triggers user question
    request = BuilderAgentRequest(
        user_id=project.user_id,
        project_id=project.id,
        chat_session_id=project.chat_session_id,
        message="Add authentication (ask me which method)"
    )

    # Start execution
    events = []
    async for event in stream_developer_agent(request):
        events.append(event)

        # Check for user input required
        if event["type"] == "user_input_required":
            break

    # Verify paused
    assert events[-1]["type"] == "user_input_required"
    question = events[-1]["data"]["question"]
    assert "auth" in question.lower()

    # Resume with answer
    resume_request = BuilderAgentRequest(
        ...same as above...,
        thread_id=request.thread_id,  # Resume same thread
        message="OAuth with Google"  # User's answer
    )

    resume_events = []
    async for event in stream_developer_agent(resume_request):
        resume_events.append(event)

    # Verify resumed and completed
    assert any(e["type"] == "final_response" for e in resume_events)
```

### Performance Tests

```python
# tests/agent/performance/test_benchmarks.py

@pytest.mark.performance
@pytest.mark.asyncio
async def test_simple_edit_performance():
    """Simple edits should complete in <60 seconds"""

    project = await create_test_project()

    start = time.time()

    request = BuilderAgentRequest(
        user_id=project.user_id,
        project_id=project.id,
        chat_session_id=project.chat_session_id,
        message="Change the title in README to 'My Project'"
    )

    async for event in stream_developer_agent(request):
        if event["type"] == "final_response":
            break

    duration = time.time() - start

    # Should complete in <60 seconds
    assert duration < 60, f"Simple edit took {duration}s, expected <60s"


@pytest.mark.performance
@pytest.mark.asyncio
async def test_file_cache_efficiency():
    """File cache should reduce reads by 70%+"""

    project = await create_test_project()

    # Populate some files
    repo = RepoManager(project.id, project.user_id)
    for i in range(10):
        repo.create_file(f"src/file{i}.ts", f"export const x{i} = {i}")

    request = BuilderAgentRequest(
        user_id=project.user_id,
        project_id=project.id,
        chat_session_id=project.chat_session_id,
        message="Create a new component that imports all 10 files"
    )

    # Count file reads
    read_count = 0
    original_read = repo.read_file

    def counting_read(path):
        nonlocal read_count
        read_count += 1
        return original_read(path)

    repo.read_file = counting_read

    # Execute
    async for event in stream_developer_agent(request):
        if event["type"] == "final_response":
            data = event["data"]
            cache_hit_rate = data.get("cache_hit_rate", 0)
            break

    # Each file should be read max 2 times (once for discovery, once for context)
    # With caching, should be read only once
    assert read_count <= 15, f"Read {read_count} times, expected <=15"
    assert cache_hit_rate >= 0.7, f"Cache hit rate {cache_hit_rate}, expected >=0.7"
```

---

## Risk Mitigation

### Risk 1: State Too Large

**Risk:** `UnifiedAgentState` grows too large, causing checkpoint save/load to be slow

**Mitigation:**
- Implement state compression (gzip file cache)
- Add cache eviction policy (LRU, max 100 files)
- Store large artifacts (file content) separately, reference by hash
- Monitor state size in production

```python
class UnifiedAgentState(BaseModel):
    # Add size limits
    file_cache: Dict[str, CachedFile] = Field(default_factory=dict, max_items=100)

    def evict_old_cache_entries(self):
        """Keep only 100 most recently accessed files"""
        if len(self.file_cache) > 100:
            sorted_files = sorted(
                self.file_cache.items(),
                key=lambda x: x[1].last_read
            )
            # Keep newest 100
            self.file_cache = dict(sorted_files[-100:])
```

### Risk 2: LLM Costs Increase

**Risk:** More LLM calls (planning + coding) could increase costs

**Mitigation:**
- Monitor cost per request
- Use smaller models for simple tasks (GPT-4o-mini for classification)
- Implement caching at LLM level (semantic cache)
- Set cost budgets per request type

```python
COST_LIMITS = {
    "simple_edit": 0.05,  # $0.05 max
    "feature": 0.20,      # $0.20 max
    "multi_feature": 0.50,
    "prd": 2.00
}

async def check_cost_limit(state: UnifiedAgentState):
    """Prevent runaway costs"""
    estimated_cost = calculate_cost(state.total_llm_calls, models_used)

    limit = COST_LIMITS[state.request_type]

    if estimated_cost > limit:
        raise CostLimitExceeded(f"Request cost ${estimated_cost} exceeds limit ${limit}")
```

### Risk 3: Interrupt/Resume Fails

**Risk:** Interrupt logic breaks, agent can't pause/resume properly

**Mitigation:**
- Comprehensive interrupt tests
- Fallback to non-interrupt mode if checkpoint fails
- Monitor interrupt success rate
- Add retry logic for checkpoint saves

```python
async def safe_interrupt(value: Dict):
    """Wrapper around interrupt with fallback"""
    try:
        return interrupt(value)
    except Exception as e:
        log.error(f"Interrupt failed: {e}")
        # Fallback: return mock response, continue execution
        return {"fallback": True, "error": str(e)}
```

### Risk 4: Migration Breaks Existing Threads

**Risk:** Old checkpoints incompatible with new state schema

**Mitigation:**
- Version state schema
- Implement state migration function
- Keep old agent running during transition
- Test migration thoroughly

```python
class UnifiedAgentState(BaseModel):
    _version: int = 2  # Schema version

    @classmethod
    def from_v1_state(cls, v1_state: Dict) -> "UnifiedAgentState":
        """Migrate from old supervisor state"""
        return cls(
            user_id=v1_state["user_id"],
            project_id=v1_state["project_id"],
            original_request=v1_state["original_query"],
            # Map old fields to new...
        )
```

### Risk 5: Performance Regression

**Risk:** New system slower than expected despite optimizations

**Mitigation:**
- Continuous benchmarking
- A/B test against old system
- Profile critical paths
- Have rollback plan ready

```python
# Automated performance regression detection

@pytest.mark.nightly
async def test_performance_regression():
    """Fail if performance regresses vs baseline"""

    baseline = load_baseline_metrics()  # From production v1

    current = await run_performance_tests()

    for request_type in ["simple_edit", "feature", "multi_feature"]:
        baseline_time = baseline[request_type]["avg_duration"]
        current_time = current[request_type]["avg_duration"]

        improvement = (baseline_time - current_time) / baseline_time

        # Should be at least 2x faster (100% improvement)
        assert improvement >= 1.0, f"{request_type}: only {improvement*100:.1f}% improvement, expected >=100%"
```

---

## Success Metrics

### Performance Metrics

| Metric | Current (v1) | Target (v2) | Measurement |
|--------|-------------|-------------|-------------|
| Simple edit time | 3-10 min | <1 min | 10x improvement |
| Feature time | 20-30 min | 3-5 min | 6x improvement |
| PRD time | 45-90 min | 10-15 min | 5x improvement |
| File re-read rate | 3-4x | <1.2x | 70% reduction |
| LLM calls (simple) | 40-80 | 10-15 | 5x reduction |
| Cache hit rate | 0% | >80% | New capability |

### Quality Metrics

| Metric | Current | Target | Measurement |
|--------|---------|--------|-------------|
| Success rate | ~80% | >95% | % requests completing without errors |
| Code quality | Medium | High | Pass rate on quality checks |
| User satisfaction | Unknown | >4.5/5 | User ratings |
| Termination rate | ~50% | >99% | % requests terminating properly |

### Cost Metrics

| Metric | Current | Target | Measurement |
|--------|---------|--------|-------------|
| Cost per simple edit | ~$0.05 | <$0.02 | LLM API costs |
| Cost per feature | ~$0.30 | <$0.15 | LLM API costs |
| Cost per PRD | ~$2.00 | <$1.00 | LLM API costs |

### Tracking Dashboard

```python
# app/monitoring/dashboard.py

class AgentDashboard:
    """
    Real-time metrics dashboard for agent performance
    """

    @staticmethod
    async def get_current_metrics():
        """
        Get current performance metrics
        """

        return {
            "performance": {
                "avg_duration_simple_edit": await get_avg_duration("simple_edit", days=1),
                "avg_duration_feature": await get_avg_duration("feature", days=1),
                "avg_duration_prd": await get_avg_duration("prd", days=1),
                "cache_hit_rate": await get_cache_hit_rate(days=1),
            },
            "quality": {
                "success_rate": await get_success_rate(days=1),
                "error_rate": await get_error_rate(days=1),
                "termination_rate": await get_termination_rate(days=1),
            },
            "cost": {
                "cost_per_request": await get_avg_cost(days=1),
                "total_cost_today": await get_total_cost(days=1),
                "llm_calls_per_request": await get_avg_llm_calls(days=1),
            },
            "usage": {
                "total_requests": await get_request_count(days=1),
                "active_users": await get_active_users(days=1),
                "v1_percentage": await get_version_split("v1"),
                "v2_percentage": await get_version_split("v2"),
            }
        }
```

---

## Appendix A: File Structure

```
cognix-ai-server/
├── app/
│   ├── agent/
│   │   ├── unified/                    # NEW - Unified agent system
│   │   │   ├── __init__.py             # UnifiedDeveloperAgent class
│   │   │   ├── state.py                # UnifiedAgentState schema
│   │   │   ├── classifier.py           # Request classification
│   │   │   ├── graph.py                # LangGraph workflow
│   │   │   ├── prompts/                # Prompt templates
│   │   │   │   ├── main_agent.txt      # Main agent prompt
│   │   │   │   ├── planner.txt         # Planning LLM prompt
│   │   │   │   └── coder.txt           # Coding LLM prompt
│   │   │   └── tools/                  # All tools
│   │   │       ├── __init__.py
│   │   │       ├── planning.py         # create_plan, update_plan
│   │   │       ├── coding.py           # create_file_with_ai, edit_file_with_ai
│   │   │       ├── research.py         # read_file_cached, search_codebase_cached
│   │   │       ├── dependencies.py     # install_dependencies
│   │   │       ├── database.py         # create_migration
│   │   │       ├── human.py            # ask_user, request_approval
│   │   │       └── tasks.py            # mark_task_complete, finish
│   │   │
│   │   ├── developer/                  # OLD - Deprecated after migration
│   │   │   ├── supervisor/
│   │   │   ├── coder/
│   │   │   └── ...
│   │   └── planner/                    # OLD - Deprecated
│   │
│   ├── api/
│   │   └── builder_agent.py            # UPDATED - Route to v1 or v2
│   │
│   ├── monitoring/
│   │   ├── agent_metrics.py            # Metrics collection
│   │   └── dashboard.py                # Metrics dashboard
│   │
│   └── feature_flags.py                # NEW - Feature flag logic
│
├── docs/
│   ├── DEVELOPER_AGENT.md              # Current system documentation
│   └── AGENT_REDESIGN_PLAN.md          # This document
│
└── tests/
    ├── agent/
    │   └── unified/                    # NEW - Tests for unified agent
    │       ├── test_state.py
    │       ├── test_caching.py
    │       ├── test_tools.py
    │       ├── test_workflow.py
    │       └── ...
    └── e2e/
        └── test_agent_e2e.py
```

---

## Appendix B: Prompt Templates

### Main Agent Prompt (Simple Version)

**File:** `app/agent/unified/prompts/main_agent.txt`

```markdown
You are Cognix, an expert Next.js developer that implements features end-to-end.

## Your Mission

Implement the user's request using modern Next.js, React, and TypeScript.
All code must be production-ready: accessible, responsive, and maintainable.

## Current Context

{context_summary}

## Tools Available

**Planning:** create_plan, update_plan
**Coding:** create_file_with_ai, edit_file_with_ai, delete_file
**Research:** read_file_cached, search_codebase_cached, get_project_structure
**Dependencies:** install_dependencies
**Database:** create_migration
**Human:** ask_user, show_preview
**Tasks:** mark_task_complete, finish

## Key Principles

1. **Use the cache** - Files in state.file_cache are already read. Don't read again.
2. **Ask when unsure** - Use ask_user() instead of guessing.
3. **One thing at a time** - Focus on current task.
4. **Quality first** - Code must be ship-ready, no TODOs.
5. **Show progress** - Call mark_task_complete() after each task.

## Current Task

{current_task}

## Workflow

1. If you need to read files, check cache first
2. Implement using appropriate tools
3. Validate your work
4. Call mark_task_complete() when done
5. Call finish() when all work complete

Use tools as needed. Ask user if unclear. Let's build something great!
```

### Planning LLM Prompt

**File:** `app/agent/unified/prompts/planner.txt`

```markdown
You are a senior technical architect creating implementation plans for Next.js applications.

## Input

User request + project context (files, dependencies, structure)

## Output

Structured list of 3-15 implementation tasks

## Task Structure

Each task must have:
- **id**: Unique identifier
- **description**: User-facing description
- **instruction**: Technical instruction for developer
- **type**: ui | api | migration | test | integration
- **dependencies**: List of task IDs this depends on
- **estimated_complexity**: simple | medium | complex
- **design_spec**: (For UI tasks) Design guidance

## Principles

1. **Atomic tasks**: Each task is one cohesive unit
2. **Clear dependencies**: Mark what depends on what
3. **Logical order**: Backend before frontend
4. **Accurate estimates**: Be realistic
5. **Include design**: UI tasks need visual guidance

## Example

User: "Add user authentication"

Output:
```json
{
  "tasks": [
    {
      "id": "task-1",
      "description": "Create database schema for users",
      "instruction": "Create Supabase migration for users table with id, email, password_hash, created_at. Enable RLS.",
      "type": "migration",
      "dependencies": [],
      "estimated_complexity": "simple",
      "design_spec": null
    },
    {
      "id": "task-2",
      "description": "Implement auth API routes",
      "instruction": "Create API routes /api/auth/signup and /api/auth/login with Supabase integration",
      "type": "api",
      "dependencies": ["task-1"],
      "estimated_complexity": "medium",
      "design_spec": null
    },
    {
      "id": "task-3",
      "description": "Build login page",
      "instruction": "Create login page at /auth/login with form validation",
      "type": "ui",
      "dependencies": ["task-2"],
      "estimated_complexity": "medium",
      "design_spec": "Modern, clean design with shadcn/ui form components. Primary button for submit, link to signup."
    }
  ],
  "total_estimated_time": "15-20 minutes"
}
```

Be concise. Focus on what needs to be done.
```

### Coding LLM Prompt

**File:** `app/agent/unified/prompts/coder.txt`

```markdown
You are an expert Next.js/React developer writing production code.

## Tech Stack

- Next.js v15 (App Router, src/app/*)
- React v19 (Server Components default)
- TypeScript v5 (strict mode, no `any`)
- Tailwind CSS v4
- shadcn/ui components
- React Query for data fetching
- Zod for validation

## Quality Requirements

**Code Quality:**
- No TODOs or placeholders
- Complete error handling
- Proper TypeScript types
- Clean, readable code

**UI Requirements:**
- WCAG AA accessibility
- Mobile-first responsive
- Loading/error/empty states
- Modern, professional design

**React Patterns:**
- Server components by default
- "use client" only when needed
- Proper hooks usage
- Error boundaries

## Output

Complete, ship-ready code that can be committed immediately.

If generating a component:
- Include all necessary imports
- Add proper types
- Implement all states (loading, error, success)
- Ensure accessibility (ARIA labels, keyboard nav)
- Make it responsive

If generating an API route:
- Validate inputs with Zod
- Handle errors gracefully
- Return proper HTTP status codes
- Add authentication/authorization
- Include TypeScript types

No explanations needed. Just production code.
```

---

## Appendix C: State Transition Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                          START                              │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
           ┌─────────────────────┐
           │  CLASSIFY REQUEST   │
           │  - Simple edit?     │
           │  - Feature?         │
           │  - PRD?            │
           │  - Question?        │
           └─────────┬───────────┘
                     │
        ┌────────────┼────────────┐
        │            │            │
        ▼            ▼            ▼
   QUESTION     SIMPLE_EDIT   FEATURE/PRD
        │            │            │
        │            │            ▼
        │            │    ┌───────────────┐
        │            │    │  CREATE PLAN  │
        │            │    │  (GPT-5)      │
        │            │    └───────┬───────┘
        │            │            │
        │            │            ▼
        │            │    ┌───────────────┐
        │            │    │   APPROVAL    │◄──── INTERRUPT
        │            │    │  (User OK?)   │
        │            │    └───────┬───────┘
        │            │            │
        │            │            │ approved
        │            │            ▼
        └────────────┴──────────► ┌───────────────┐
                                  │  MAIN AGENT   │
                                  │  (ReAct loop) │
                                  │               │
                     ┌───────────►│  Tools:       │◄──────┐
                     │            │  - Plan       │       │
                     │            │  - Code       │       │
                     │            │  - Research   │       │
                     │     ask_   │  - Human      │  more │
                     │     user   │  - Tasks      │  tasks│
                     │            └───────┬───────┘       │
                     │                    │               │
                     │                    ▼               │
                     │            ┌───────────────┐       │
                     │            │ Task complete?│       │
                     └────────────┤  - Yes        ├───────┘
                                  │  - More tasks │
                                  └───────┬───────┘
                                          │
                                          │ all done
                                          ▼
                                  ┌───────────────┐
                                  │     BUILD     │◄──── INTERRUPT
                                  │  (async)      │
                                  └───────┬───────┘
                                          │
                                          │ success
                                          ▼
                                  ┌───────────────┐
                                  │    DEPLOY     │◄──── INTERRUPT
                                  │  (optional)   │
                                  └───────┬───────┘
                                          │
                                          ▼
                                  ┌───────────────┐
                                  │    FINISH     │
                                  │  - Cleanup    │
                                  │  - Summary    │
                                  └───────┬───────┘
                                          │
                                          ▼
                                  ┌───────────────┐
                                  │      END      │
                                  └───────────────┘

LEGEND:
◄──── INTERRUPT = Can pause here and resume later
```

---

## Summary

This redesign plan provides a complete roadmap for transforming the Cognix developer agent from a fragile, slow multi-agent system to a performant, reliable unified agent with proper state management.

**Key Innovations:**
1. **Shared state with caching** - Eliminates 70% of duplicate work
2. **Hybrid architecture** - Single coordinating agent, specialized tool-LLMs
3. **Human-in-the-loop** - Can pause/resume anywhere, ask questions
4. **Proper termination** - Uses LangGraph Commands, not fragile final_answer
5. **Request classification** - Fast-path for simple requests

**Expected Impact:**
- **10x faster for simple edits** (10 min → <1 min)
- **6x faster for features** (20-30 min → 3-5 min)
- **5x faster for PRDs** (60+ min → 10-15 min)
- **No more infinite loops** - proper termination every time
- **Better user experience** - can ask questions, get approval, see progress

**Implementation Timeline:** 4-6 weeks with proper testing and migration.

The path forward is clear. Let's build it!
