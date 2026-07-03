# Memory System Design for Unified Agent (Hybrid Mem0 Architecture)

**Version:** 2.0 (Hybrid Mem0)
**Date:** 2025-01-XX
**Related:** AGENT_REDESIGN_PLAN.md

---

## Executive Summary

The current Zep-based memory system has fundamental issues:
- **External dependency** - Third-party service with reliability issues
- **Slow retrieval** - 60-second timeouts blocking agent startup
- **Poor context quality** - Generic summarization loses important details
- **No persistence across pauses** - Loses context when agent resumes

This document proposes a **hybrid memory system** combining **Mem0's intelligence** with **custom speed optimizations**:

### Hybrid Architecture Benefits

✅ **Best of both worlds**: Mem0's semantic understanding + custom caching for speed
✅ **1-5s initial load** (Mem0 retrieval with timeout)
✅ **<500ms subsequent operations** (cached in state)
✅ **Intelligent fact extraction** (Mem0 handles semantic understanding)
✅ **Graceful fallback** (works even if Mem0 is slow/down)
✅ **Three-layer memory**: Thread (state), Project (Mem0 + Supabase), User (Mem0 + Supabase)

---

## Table of Contents

1. [Why Hybrid Mem0?](#why-hybrid-mem0)
2. [Memory Architecture](#memory-architecture)
3. [Implementation Details](#implementation-details)
4. [Usage Examples](#usage-examples)
5. [Migration from Zep](#migration-from-zep)

---

## Why Hybrid Mem0?

### Option A: Pure Mem0
**Pros:**
- Smart fact extraction
- Semantic understanding
- No manual rules

**Cons:**
- API latency (1-5s per call)
- Cost per request
- Can fail/timeout
- Multiple calls = slow

### Option B: Pure Custom
**Pros:**
- Blazing fast (<100ms)
- No external API
- Zero cost
- Fully reliable

**Cons:**
- Manual extraction rules
- Less intelligent
- Misses nuance
- Harder to maintain

### ✅ **Option C: Hybrid (Our Choice)**

**How it Works:**
```
┌──────────────────────────────────────────────────┐
│  HYBRID MEMORY ARCHITECTURE                      │
├──────────────────────────────────────────────────┤
│                                                  │
│  Load Phase (Thread Start):                     │
│    1. Load Mem0 (1-5s, one-time)               │
│    2. Cache in state (instant thereafter)       │
│                                                  │
│  Runtime Phase (During execution):              │
│    1. Read from cache (< 500ms)                 │
│    2. Update cache in memory                     │
│    3. No Mem0 calls!                            │
│                                                  │
│  Save Phase (Thread End):                       │
│    1. Save to Supabase (structured backup)      │
│    2. Add to Mem0 (async, non-blocking)         │
│                                                  │
└──────────────────────────────────────────────────┘
```

**Benefits:**
- ✅ **1-5s initial load** (acceptable one-time cost)
- ✅ **<500ms all subsequent ops** (cached in state)
- ✅ **Intelligent extraction** (Mem0 does the hard work)
- ✅ **Reliable** (fallback to Supabase if Mem0 slow)
- ✅ **Cost-effective** (1 Mem0 call per thread, not per operation)

---

## Memory Architecture

### Three-Layer Hybrid Memory System

```
┌─────────────────────────────────────────────────────────────┐
│                 HYBRID MEMORY LAYERS                         │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  1. THREAD MEMORY (Short-term)                             │
│     Storage: In UnifiedAgentState (cached)                 │
│     Source: Mem0 (loaded once) + Runtime updates           │
│     Speed: < 500ms                                         │
│     Purpose: "What did we just talk about?"                │
│                                                             │
│  2. PROJECT MEMORY (Medium-term)                           │
│     Storage: Mem0 (primary) + Supabase (backup/structured) │
│     Load: 1-5s from Mem0, cache in state                   │
│     Speed: Fast after initial load                         │
│     Purpose: "What have we built in this project?"         │
│                                                             │
│  3. USER PREFERENCES (Long-term)                           │
│     Storage: Mem0 (primary) + Supabase (backup/structured) │
│     Load: 1-5s from Mem0, cache in state                   │
│     Speed: Fast after initial load                         │
│     Purpose: "What does this user typically prefer?"       │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### Layer 1: Thread Memory (Cached Mem0 Context)

**What It Stores:**
- Messages in current thread (user + AI)
- Tasks completed in this thread
- Files modified in this thread
- User's intent/goal for this thread
- **Mem0 context (cached at thread start)**

**Where It Lives:**
- Embedded in `UnifiedAgentState`
- Mem0 loaded once at thread start
- Cached for entire thread duration
- Saved via checkpointing

**Updated State Schema:**
```python
class UnifiedAgentState(BaseModel):
    # Thread Memory
    thread_id: str
    messages: List[BaseMessage]
    completed_tasks: List[CompletedTask]
    current_intent: str

    # File cache (custom, instant)
    file_cache: Dict[str, CachedFile]

    # NEW: Mem0 context cache (loaded once, used many times)
    mem0_context_cache: Optional[Mem0ContextCache] = None

    # Fallback: Structured memory (if Mem0 fails)
    structured_memory: Optional[StructuredMemory] = None


class Mem0ContextCache(BaseModel):
    """Cached Mem0 context for this thread"""
    loaded_at: datetime
    project_memories: List[Dict]  # Cached Mem0 project memories
    user_preferences: List[Dict]  # Cached Mem0 user preferences
    recent_facts: List[Dict]      # Recent facts from this thread

    # Metadata
    load_duration_ms: int         # How long Mem0 took to load
    source: str = "mem0"          # "mem0" or "fallback"
```

**Usage:**
```python
# Agent starts with cached Mem0 context
state = load_checkpoint(thread_id)

# First access: Load from Mem0 (1-5s)
if not state.mem0_context_cache:
    state.mem0_context_cache = await load_mem0_context(user_id, project_id)

# Subsequent access: Instant from cache
memories = state.mem0_context_cache.project_memories  # <1ms!
```

### Layer 2: Project Memory (Mem0 + Supabase Hybrid)

**What It Stores:**
- Project architecture decisions ("Uses Supabase for database")
- Key components and their locations
- Integrations and APIs used
- Design system choices
- Common patterns in this project

**Where It Lives:**
- **Primary**: Mem0 (smart extraction, semantic search)
- **Backup**: Supabase `project_memory` table (structured, reliable)
- **Runtime**: Cached in `state.mem0_context_cache`

**Mem0 Structure:**
```python
# Mem0 stores memories as natural facts
await mem0.add(
    messages=[
        {"role": "user", "content": "Created navbar component at src/app/components/navbar.tsx"},
        {"role": "assistant", "content": "I've created a responsive navbar with authentication state"}
    ],
    user_id=user_id,
    metadata={
        "project_id": project_id,
        "memory_type": "component",
        "importance": 7,
        "thread_id": thread_id
    }
)

# Mem0 automatically extracts:
# - "Project has a navbar component"
# - "Navbar is at src/app/components/navbar.tsx"
# - "Navbar includes authentication state"
```

**Supabase Backup Schema** (for reliability & structured queries):
```sql
CREATE TABLE project_memory (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES projects(id),
    memory_type TEXT NOT NULL, -- 'architecture', 'component', 'integration', 'pattern'
    key TEXT NOT NULL,         -- 'navbar_component', 'database_provider'
    value JSONB NOT NULL,      -- Structured data
    importance INT DEFAULT 5,  -- 1-10

    -- Mem0 integration
    mem0_memory_id TEXT,       -- Reference to Mem0 memory
    last_synced_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    created_by_thread TEXT,

    UNIQUE(project_id, memory_type, key)
);

CREATE INDEX idx_project_memory_lookup ON project_memory(project_id, memory_type);
CREATE INDEX idx_project_memory_importance ON project_memory(project_id, importance DESC);
CREATE INDEX idx_project_memory_mem0 ON project_memory(mem0_memory_id);
```

**Example Hybrid Entry:**

**Mem0 stores** (semantic, natural):
```json
{
  "memory": "User prefers Stripe for payments. Setup complete with checkout page at /checkout and webhook at /api/webhooks/stripe.",
  "metadata": {
    "project_id": "proj-123",
    "memory_type": "integration",
    "importance": 9
  }
}
```

**Supabase mirrors** (structured, queryable):
```json
{
  "project_id": "proj-123",
  "memory_type": "integration",
  "key": "payment_provider",
  "value": {
    "provider": "stripe",
    "api_routes": ["/api/checkout", "/api/webhooks/stripe"],
    "setup_complete": true
  },
  "importance": 9,
  "mem0_memory_id": "mem0-abc123"
}
```

### Layer 3: User Preferences (Mem0 + Supabase Hybrid)

**What It Stores:**
- User's preferred libraries/tools
- Code style preferences
- Design preferences
- Common requests/patterns

**Where It Lives:**
- **Primary**: Mem0 (learns patterns automatically)
- **Backup**: Supabase `user_preferences` table
- **Runtime**: Cached in `state.mem0_context_cache`

**Mem0 Structure:**
```python
# Mem0 learns user preferences across projects
await mem0.add(
    messages=[
        {"role": "user", "content": "Use shadcn/ui for the components"},
        {"role": "assistant", "content": "I'll use shadcn/ui for all UI components"}
    ],
    user_id=user_id,
    metadata={
        "preference_type": "library",
        "confidence": 0.8
    }
)

# Across multiple projects, Mem0 extracts:
# - "User prefers shadcn/ui for UI components (confidence: 0.95)"
# - "User likes minimal, clean designs"
# - "User uses kebab-case for file naming"
```

**Supabase Backup Schema:**
```sql
CREATE TABLE user_preferences (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    preference_type TEXT NOT NULL, -- 'library', 'style', 'pattern'
    key TEXT NOT NULL,
    value JSONB NOT NULL,
    confidence FLOAT DEFAULT 0.5,
    observation_count INT DEFAULT 1,

    -- Mem0 integration
    mem0_memory_id TEXT,
    last_synced_at TIMESTAMPTZ,

    last_observed TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW(),

    UNIQUE(user_id, preference_type, key)
);

CREATE INDEX idx_user_preferences_lookup ON user_preferences(user_id, preference_type);
CREATE INDEX idx_user_preferences_confidence ON user_preferences(user_id, confidence DESC);
```

---

## Implementation Details

### Hybrid Memory System Class

**File:** `app/agent/unified/memory_hybrid.py`

```python
from typing import Dict, List, Optional
from datetime import datetime
import asyncio
from mem0 import MemoryClient
from app.supabase.server import supabase
from app.agent.unified.state import UnifiedAgentState

class HybridMemorySystem:
    """
    Hybrid memory using Mem0 + Supabase.

    Strategy:
    1. Load from Mem0 once at thread start (1-5s)
    2. Cache in state for instant access
    3. Fallback to Supabase if Mem0 slow/fails
    4. Save to both at thread end (async)
    """

    def __init__(self):
        self.mem0 = MemoryClient(api_key=os.getenv("MEM0_API_KEY"))
        self.mem0_timeout = 5.0  # 5s max for Mem0

    async def load_memory_for_thread(
        self,
        user_id: str,
        project_id: str,
        thread_id: str,
        is_new_thread: bool = False
    ) -> Mem0ContextCache:
        """
        Load memory at thread start.

        Fast path: <500ms if cached in checkpoint
        Slow path: 1-5s if loading from Mem0
        Fallback: <500ms from Supabase if Mem0 fails
        """

        # 1. If resuming thread, load from checkpoint cache
        if not is_new_thread:
            cached = await self._load_from_checkpoint(thread_id)
            if cached:
                return cached  # <500ms, already has Mem0 context!

        # 2. Try loading from Mem0 (with timeout)
        try:
            start = datetime.now()

            mem0_context = await asyncio.wait_for(
                self._load_from_mem0(user_id, project_id),
                timeout=self.mem0_timeout
            )

            duration = (datetime.now() - start).total_seconds() * 1000

            return Mem0ContextCache(
                loaded_at=datetime.now(),
                project_memories=mem0_context["project"],
                user_preferences=mem0_context["user"],
                recent_facts=[],
                load_duration_ms=int(duration),
                source="mem0"
            )

        except asyncio.TimeoutError:
            # Mem0 too slow, fallback to Supabase
            return await self._load_from_supabase_fallback(user_id, project_id)

        except Exception as e:
            # Mem0 failed, fallback to Supabase
            print(f"Mem0 error: {e}, using Supabase fallback")
            return await self._load_from_supabase_fallback(user_id, project_id)


    async def _load_from_checkpoint(self, thread_id: str) -> Optional[Mem0ContextCache]:
        """Load cached Mem0 context from checkpoint"""

        result = await supabase.table("agent_checkpoints")\
            .select("state")\
            .eq("thread_id", thread_id)\
            .order("created_at", desc=True)\
            .limit(1)\
            .execute()

        if not result.data:
            return None

        state_dict = result.data[0]["state"]

        # Extract cached Mem0 context
        if "mem0_context_cache" in state_dict:
            return Mem0ContextCache(**state_dict["mem0_context_cache"])

        return None


    async def _load_from_mem0(self, user_id: str, project_id: str) -> Dict:
        """
        Load memories from Mem0.

        Expected time: 1-5s
        """

        # Load project memories and user preferences in parallel
        project_task = self.mem0.search(
            query="What have we built in this project? List components, integrations, architecture decisions.",
            user_id=user_id,
            metadata={"project_id": project_id},
            limit=20
        )

        user_task = self.mem0.search(
            query="What are the user's preferences for libraries, design style, and code patterns?",
            user_id=user_id,
            limit=15
        )

        project_memories, user_memories = await asyncio.gather(
            project_task,
            user_task
        )

        return {
            "project": project_memories["results"],
            "user": user_memories["results"]
        }


    async def _load_from_supabase_fallback(
        self,
        user_id: str,
        project_id: str
    ) -> Mem0ContextCache:
        """
        Fallback: Load from Supabase if Mem0 fails/slow.

        Expected time: <500ms
        """

        start = datetime.now()

        # Load from Supabase tables in parallel
        project_task = supabase.table("project_memory")\
            .select("*")\
            .eq("project_id", project_id)\
            .order("importance", desc=True)\
            .limit(20)\
            .execute()

        user_task = supabase.table("user_preferences")\
            .select("*")\
            .eq("user_id", user_id)\
            .gte("confidence", 0.6)\
            .order("confidence", desc=True)\
            .limit(15)\
            .execute()

        project_result, user_result = await asyncio.gather(
            project_task,
            user_task
        )

        # Convert Supabase format to Mem0-like format
        project_memories = [
            {
                "memory": self._format_memory_text(m),
                "metadata": {
                    "memory_type": m["memory_type"],
                    "key": m["key"],
                    "importance": m["importance"]
                }
            }
            for m in (project_result.data or [])
        ]

        user_preferences = [
            {
                "memory": self._format_preference_text(p),
                "metadata": {
                    "preference_type": p["preference_type"],
                    "confidence": p["confidence"]
                }
            }
            for p in (user_result.data or [])
        ]

        duration = (datetime.now() - start).total_seconds() * 1000

        return Mem0ContextCache(
            loaded_at=datetime.now(),
            project_memories=project_memories,
            user_preferences=user_preferences,
            recent_facts=[],
            load_duration_ms=int(duration),
            source="supabase_fallback"
        )


    def _format_memory_text(self, memory_row: dict) -> str:
        """Convert Supabase row to natural language memory"""

        mem_type = memory_row["memory_type"]
        key = memory_row["key"]
        value = memory_row["value"]

        if mem_type == "component":
            return f"Project has a {key} component at {value.get('path')}. Purpose: {value.get('purpose', 'N/A')}"

        elif mem_type == "integration":
            return f"Project uses {value.get('provider')} for {key}. Setup: {value.get('setup_complete', False)}"

        elif mem_type == "architecture":
            return f"Architecture decision: {key} = {value.get('provider', value)}"

        else:
            return f"{key}: {value}"


    def _format_preference_text(self, pref_row: dict) -> str:
        """Convert Supabase preference to natural language"""

        pref_type = pref_row["preference_type"]
        key = pref_row["key"]
        value = pref_row["value"]
        confidence = pref_row["confidence"]

        if pref_type == "library":
            return f"User prefers {value.get('preferred')} for {key} (confidence: {confidence:.0%})"

        elif pref_type == "style":
            return f"User's {key}: {value.get('preferred')} (confidence: {confidence:.0%})"

        else:
            return f"User pattern for {key}: {value} (confidence: {confidence:.0%})"


    async def save_memory_after_thread(
        self,
        state: UnifiedAgentState
    ):
        """
        Save memories after thread completes.

        Strategy:
        1. Save to Supabase immediately (structured, reliable)
        2. Add to Mem0 async (intelligent, non-blocking)
        """

        # Extract facts from completed work
        facts = self._extract_facts_from_state(state)

        # Save to Supabase (blocking, fast)
        await self._save_to_supabase(state, facts)

        # Add to Mem0 (async, non-blocking)
        asyncio.create_task(self._save_to_mem0_async(state, facts))


    def _extract_facts_from_state(self, state: UnifiedAgentState) -> List[Dict]:
        """
        Extract facts from completed work.

        Simple extraction - Mem0 will make it intelligent.
        """

        facts = []

        for task in state.completed_tasks:
            # Component creation
            for file in task.files_created:
                if "component" in file.lower():
                    facts.append({
                        "type": "component",
                        "key": self._extract_component_name(file),
                        "value": {
                            "path": file,
                            "purpose": task.summary,
                            "created_in": state.thread_id
                        },
                        "importance": 7,
                        "message": f"Created {self._extract_component_name(file)} component at {file}. {task.summary}"
                    })

            # Integration detection
            if any(keyword in task.summary.lower() for keyword in ["stripe", "supabase", "auth", "payment"]):
                facts.append({
                    "type": "integration",
                    "key": self._extract_integration_name(task),
                    "value": {
                        "provider": self._extract_provider(task),
                        "setup_complete": True
                    },
                    "importance": 9,
                    "message": f"Integrated {self._extract_provider(task)} for {self._extract_integration_name(task)}. {task.summary}"
                })

        return facts


    async def _save_to_supabase(self, state: UnifiedAgentState, facts: List[Dict]):
        """Save facts to Supabase (structured backup)"""

        for fact in facts:
            await supabase.table("project_memory").upsert({
                "project_id": state.project_id,
                "memory_type": fact["type"],
                "key": fact["key"],
                "value": fact["value"],
                "importance": fact["importance"],
                "created_by_thread": state.thread_id,
                "updated_at": datetime.now().isoformat()
            }).execute()


    async def _save_to_mem0_async(self, state: UnifiedAgentState, facts: List[Dict]):
        """
        Add facts to Mem0 (async, non-blocking).

        Mem0 will extract semantic meaning and relationships.
        """

        try:
            for fact in facts:
                # Add to Mem0 as a conversation
                await self.mem0.add(
                    messages=[
                        {
                            "role": "assistant",
                            "content": fact["message"]
                        }
                    ],
                    user_id=state.user_id,
                    metadata={
                        "project_id": state.project_id,
                        "memory_type": fact["type"],
                        "importance": fact["importance"],
                        "thread_id": state.thread_id
                    }
                )

            print(f"Added {len(facts)} facts to Mem0 for project {state.project_id}")

        except Exception as e:
            # Mem0 save failed - not critical since we saved to Supabase
            print(f"Mem0 save error (non-critical): {e}")


    def _extract_component_name(self, file_path: str) -> str:
        """Extract component name from file path"""
        basename = os.path.basename(file_path)
        name = basename.split(".")[0]
        return name.replace("-", "_").replace(" ", "_")


    def _extract_integration_name(self, task) -> str:
        """Extract integration name from task"""
        summary_lower = task.summary.lower()

        if "payment" in summary_lower or "stripe" in summary_lower:
            return "payment_provider"
        elif "auth" in summary_lower:
            return "authentication"
        elif "database" in summary_lower:
            return "database"
        else:
            return "integration"


    def _extract_provider(self, task) -> str:
        """Extract provider from task summary"""
        summary_lower = task.summary.lower()

        providers = {
            "stripe": "stripe",
            "supabase": "supabase",
            "auth0": "auth0",
            "clerk": "clerk",
            "firebase": "firebase"
        }

        for keyword, provider in providers.items():
            if keyword in summary_lower:
                return provider

        return "unknown"
```

### Memory Integration with Agent

**Update to main agent initialization:**

```python
from app.agent.unified.memory_hybrid import HybridMemorySystem

async def main_agent_node(state: UnifiedAgentState) -> UnifiedAgentState:
    """
    Main agent node with hybrid Mem0 memory.
    """

    memory_system = HybridMemorySystem()

    # Load memory (fast if cached, 1-5s if from Mem0, <500ms if fallback)
    if not state.mem0_context_cache:
        state.mem0_context_cache = await memory_system.load_memory_for_thread(
            user_id=state.user_id,
            project_id=state.project_id,
            thread_id=state.thread_id,
            is_new_thread=(state.current_task_index == 0 and not state.messages)
        )

    # Build agent with memory-enhanced prompt
    agent = create_react_agent(
        llm=get_llm("anthropic/claude-sonnet-4.5"),
        tools=[...],
        state_modifier=lambda s: build_memory_prompt(s, state.mem0_context_cache)
    )

    # Run agent (all memory access from cache - instant!)
    result = await agent.ainvoke(
        {"messages": state.messages + [HumanMessage(get_current_task(state))]},
        config={"configurable": {"state": state, ...}}
    )

    state.messages = result["messages"]

    return state


def build_memory_prompt(state: UnifiedAgentState, mem0_cache: Mem0ContextCache) -> str:
    """
    Build agent prompt with cached Mem0 context.
    """

    # Format project memories
    project_context = "\n".join([
        f"- {m['memory']}" for m in mem0_cache.project_memories[:10]
    ])

    # Format user preferences
    user_context = "\n".join([
        f"- {p['memory']}" for p in mem0_cache.user_preferences[:5]
    ])

    # Recent thread context
    thread_context = ""
    if state.completed_tasks:
        last_task = state.completed_tasks[-1]
        thread_context = f"Last completed: {last_task.summary}"

    return f"""You are Cognix, implementing: {state.original_request}

## Recent Work
{thread_context or "Starting new task"}

## Project Knowledge (from Mem0)
{project_context or "New project"}

## User Preferences (from Mem0)
{user_context or "No preferences learned yet"}

## Files in Cache
{list(state.file_cache.keys())}

## Current Task
{get_current_task(state)}

Use tools to implement. Check cache before reading files. Call finish() when done.

Memory source: {mem0_cache.source} (loaded in {mem0_cache.load_duration_ms}ms)
"""


async def finish_node(state: UnifiedAgentState) -> UnifiedAgentState:
    """
    Finish node - save memories after thread completes.
    """

    memory_system = HybridMemorySystem()

    # Save memories (Supabase + Mem0)
    await memory_system.save_memory_after_thread(state)

    return state
```

### Database Migrations

```sql
-- Add Mem0 integration to existing tables

ALTER TABLE project_memory
ADD COLUMN mem0_memory_id TEXT,
ADD COLUMN last_synced_at TIMESTAMPTZ;

CREATE INDEX idx_project_memory_mem0 ON project_memory(mem0_memory_id);


ALTER TABLE user_preferences
ADD COLUMN mem0_memory_id TEXT,
ADD COLUMN last_synced_at TIMESTAMPTZ;

CREATE INDEX idx_user_preferences_mem0 ON user_preferences(mem0_memory_id);
```

---

## Usage Examples

### Example 1: Simple Reference ("Make it blue")

**Conversation:**
```
User: "Add a navbar to the app"

Agent (Thread Start):
  1. Loads Mem0 context (2s, one-time)
  2. Caches in state.mem0_context_cache
  3. Creates navbar at src/app/components/navbar.tsx

Agent (Thread End):
  1. Saves to Supabase: component.navbar = {...}
  2. Adds to Mem0 (async): "Created navbar component at src/app/components/navbar.tsx"

---

User: "Make it blue"

Agent (Thread Start):
  1. Loads from checkpoint (< 500ms)
  2. Has cached Mem0 context from previous message!
  3. No Mem0 API call needed

Agent thinks:
  - mem0_context_cache has: "Created navbar component"
  - file_cache has: navbar.tsx content
  - User wants: blue navbar

Agent:
  1. Reads navbar.tsx from cache (instant)
  2. Edits color to blue
  3. Updates cache

Response: "Changed navbar color to blue"
```

**Memory Flow:**
```python
# First message - Load from Mem0
mem0_cache = await memory_system.load_memory_for_thread(...)
# Takes 2s, loads project context

state.mem0_context_cache = mem0_cache
# Cached! All subsequent access < 1ms

# Second message - Load from checkpoint
state = load_checkpoint(thread_id)
# state.mem0_context_cache already populated!
# No Mem0 call needed!

# Access memory
memories = state.mem0_context_cache.project_memories
# Instant! <1ms
```

**Performance:**
- First message: 2s (Mem0 load)
- Second message: < 500ms (cached)
- 4x+ faster than calling Mem0 every time!

### Example 2: Cross-Session Memory with Mem0 Intelligence

**Session 1 (Day 1):**
```
User: "Setup Stripe for payments"

Agent:
  - Creates Stripe integration
  - Saves to Supabase (structured)
  - Adds to Mem0 (async):
      "Integrated Stripe for payments. Created checkout page at /checkout
       and webhook handler at /api/webhooks/stripe."

Mem0 extracts (intelligent):
  - "Project uses Stripe for payments"
  - "Checkout page exists at /checkout"
  - "Stripe webhook at /api/webhooks/stripe"
```

**Session 2 (Day 2, different thread):**
```
User: "Add a checkout page"

Agent loads Mem0:
  mem0_cache.project_memories includes:
    - "Project uses Stripe for payments"
    - "Checkout page exists at /checkout"

Agent thinks: "Checkout page already exists. User might want to modify it."

Agent asks: "I see there's already a checkout page at /checkout.
              Would you like me to modify it or create a different one?"

User: "Oh right, let's add a success page instead"

Agent: Creates /checkout/success page, integrates with existing Stripe flow
```

**Mem0's Intelligence:**
- Extracted semantic facts from natural description
- Linked "Stripe" + "payments" + "/checkout"
- Enabled agent to understand existing context
- Prevented duplicate work

### Example 3: Learning User Preferences Across Projects

**Mem0 learns automatically across all projects:**

```
Project 1:
User: "Use shadcn/ui for components"
→ Mem0 stores: "User prefers shadcn/ui"

Project 2:
User: "I like clean, minimal designs"
→ Mem0 connects: "User prefers shadcn/ui" + "minimal designs"

Project 3:
User: "Add a button"
Agent loads Mem0 preferences:
  - "User prefers shadcn/ui for components (confidence: high)"
  - "User likes clean, minimal designs"

Agent automatically:
  - Uses shadcn/ui button
  - Makes it minimal style
  - No need to ask!
```

**Mem0's Intelligence:**
- Semantic understanding of "shadcn/ui" preference
- Linked "minimal" design preference across projects
- Increased confidence as patterns repeat
- Agent becomes smarter over time

---

## Performance Comparison

| Metric | Zep (Current) | Pure Mem0 | Hybrid (Our Choice) |
|--------|--------------|-----------|---------------------|
| **Initial Load** | 5-60s | 1-5s | 1-5s (one-time) |
| **Subsequent Access** | 5-60s (re-loads) | 1-5s (per call) | <500ms (cached) |
| **Intelligence** | Generic summaries | ✅ Semantic | ✅ Semantic (Mem0) |
| **Reliability** | External API | External API | ✅ Fallback to Supabase |
| **Cost per Thread** | $0.01-0.05 | $0.05-0.15 | $0.01-0.02 (1-2 calls) |
| **Context Quality** | Poor | ✅ Excellent | ✅ Excellent |
| **Pause/Resume** | ❌ Loses context | Requires re-load | ✅ Cached in checkpoint |
| **Cross-session** | Limited | ✅ Full | ✅ Full |
| **Graceful Degradation** | ❌ Fails if down | ❌ Fails if down | ✅ Supabase fallback |

**Hybrid wins:**
- ✅ **Best performance**: 1-5s initial, <500ms cached
- ✅ **Best intelligence**: Mem0's semantic understanding
- ✅ **Best reliability**: Supabase fallback
- ✅ **Best cost**: 1-2 Mem0 calls per thread (vs N calls)

---

## Migration from Zep

### Migration Strategy

**Phase 1: Deploy Hybrid System**
- Add Mem0 integration
- Keep Zep running (fallback)
- New threads use Hybrid
- Test and monitor

**Phase 2: Gradual Migration**
- Migrate existing projects to Mem0
- Sync Zep → Mem0 + Supabase
- Monitor quality

**Phase 3: Remove Zep**
- Once confident, remove Zep
- 100% Hybrid system

### Data Migration Script

```python
async def migrate_from_zep_to_hybrid():
    """
    Migrate existing Zep memory to Mem0 + Supabase.
    """

    memory_system = HybridMemorySystem()
    projects = await get_all_projects()

    for project in projects:
        try:
            # Get Zep memory
            zep_memory = await get_zep_memory(
                project.user_id,
                project.chat_session_id
            )

            if not zep_memory:
                continue

            # Extract facts (use LLM for intelligence)
            facts = await extract_facts_with_llm(zep_memory)

            # Save to Supabase (structured)
            for fact in facts:
                await supabase.table("project_memory").insert({
                    "project_id": project.id,
                    "memory_type": fact["type"],
                    "key": fact["key"],
                    "value": fact["value"],
                    "importance": fact["importance"],
                    "created_by_thread": "zep_migration"
                }).execute()

            # Add to Mem0 (semantic)
            for fact in facts:
                await memory_system.mem0.add(
                    messages=[{"role": "assistant", "content": fact["text"]}],
                    user_id=project.user_id,
                    metadata={
                        "project_id": project.id,
                        "migrated_from": "zep"
                    }
                )

            print(f"Migrated {len(facts)} memories for project {project.id}")

        except Exception as e:
            print(f"Migration error for {project.id}: {e}")
            continue


async def extract_facts_with_llm(zep_memory: str) -> List[Dict]:
    """
    Use LLM to extract structured facts from Zep memory.
    """

    llm = get_llm("openai/gpt-4o-mini")

    prompt = f"""Extract structured facts from this project memory:

{zep_memory}

Output JSON array of facts:
[
  {{
    "type": "architecture|component|integration|pattern",
    "key": "...",
    "value": {{...}},
    "text": "Natural language description",
    "importance": 1-10
  }},
  ...
]

Focus on:
- Architecture decisions (database, auth, etc)
- Components created and their purposes
- Integrations with third-party services
- Code patterns and preferences
"""

    result = await llm.with_structured_output(FactList).ainvoke(prompt)

    return result.facts
```

---

## Summary

### Hybrid Mem0 Architecture

**Three Layers:**
1. **Thread Memory** - Mem0 context cached in state (<500ms access)
2. **Project Memory** - Mem0 (primary) + Supabase (backup)
3. **User Preferences** - Mem0 (learns) + Supabase (structured)

**Strategy:**
- **Load once** from Mem0 at thread start (1-5s)
- **Cache** in `state.mem0_context_cache` (instant thereafter)
- **Fallback** to Supabase if Mem0 slow/fails (<500ms)
- **Save** to both Supabase (structured) and Mem0 (semantic)

**Benefits:**

✅ **1-5s initial load** (acceptable one-time cost)
✅ **<500ms all subsequent operations** (cached in state)
✅ **Intelligent semantic understanding** (Mem0 extracts meaning)
✅ **Reliable** (Supabase fallback if Mem0 fails)
✅ **Cost-effective** (1-2 Mem0 calls per thread, not per operation)
✅ **Best of both worlds** (Mem0 intelligence + custom speed)
✅ **Solves "make it blue" problem** (cached context)
✅ **Cross-session memory** (Mem0 remembers everything)
✅ **Learns user preferences** (Mem0's semantic learning)

### Implementation Effort

- **Hybrid memory class**: 4-6 hours
- **Mem0 integration**: 2-3 hours
- **State schema updates**: 1-2 hours
- **Agent integration**: 2-3 hours
- **Database migrations**: 1 hour
- **Testing**: 4-5 hours
- **Migration from Zep**: 3-4 hours

**Total: 3-4 days of work**

This hybrid approach gives us Mem0's intelligence without sacrificing speed!
