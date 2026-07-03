import asyncio
import time
from typing import Dict, List, Literal, Set, Optional, Any

from app.agent.builder.developer.agent import DeveloperCoderAgent
from app.agent.builder.developer.types import CoderCompletedFile, FileInfo
from app.agent.builder.supervisor.task_types import BackendContract, CoderTaskInput, SupervisorCoderAgentTask, SupervisorCoderAgentSubtask
from app.agent.builder.config import CODING_LLM_MODEL
from app.agent.developer.tools.utils import ToolRuntimeArgs
from app.agent.base_tool_agent import ToolCallHistoryObject
from app.agent.file_cache import FileCache
from app.database.operations import DatabaseOperations
from app.util.llm_event_streamer import LlmEventStreamer

    
class TaskExecutor:
    """
    Coordinates coder agents working on tasks given by the supervisor task agent. 
    
    Key responsibilities:
    - Analyzes task dependencies to determine execution order
    - Executes independent tasks in parallel for efficiency
    - Maintains shared context of completed work across subtasks
    - Routes tasks to appropriate specialized agents (Frontend/Backend)
    
    Architecture:
    - Creates agent instances per-task to avoid state conflicts
    - Uses topological sorting to respect file dependencies
    - Executes tasks in "waves" where each wave can run in parallel
    
    Execution Modes:
    1. execute_all_parallel(): Maximum parallelism, assumes no dependencies
    2. execute_all_sequential(): Complete serialization for comparison/debugging
    3. execute_task_list(): Dependency-aware with wave-based parallelization
    """
    
    def __init__(self, tasks: List[SupervisorCoderAgentTask], tool_runtime_args: ToolRuntimeArgs, streamer: LlmEventStreamer, file_cache: FileCache):
        """
        Initialize the task executor.
        
        Args:
            tasks: List of high-level tasks from supervisor agent
            tool_runtime_args: Runtime configuration for file operations (project id, session id , thread id, etc.)
        
        Note: We DON'T create agent instances here because agents need to be created
        per-task to avoid shared state issues when running in parallel.
        """
        self.tool_runtime_args = tool_runtime_args
        self.tasks = tasks 
        self.file_cache = file_cache
        # ✅ This is now just for cross-agent sharing
        self.completed_files_coordinator: List[FileInfo] = []
        # ✅ Shared tool call history across all agents to prevent duplicate calls
        self.shared_tool_call_history: List[ToolCallHistoryObject] = []

        self.project = DatabaseOperations().get_project(tool_runtime_args['project_id'])
        if self.project is None:
            # Retry once in case of transient failure
            import time
            time.sleep(1)
            self.project = DatabaseOperations().get_project(tool_runtime_args['project_id'])
        if self.project is None:
            raise ValueError(f"Could not load project {tool_runtime_args['project_id']} - aborting executor")

        self.repo_manager = tool_runtime_args['repo_manager']
        self.project_dependencies = self.repo_manager.get_project_packages()
        self.streamer = streamer

        # Store in tool_runtime_args so tools can mutate it in-place during this run.
        # This value will be persisted back to Supabase once all coder tasks finish.
 
        if not self.tool_runtime_args.get("architecture_doc"):
            self.tool_runtime_args["architecture_doc"] = ""
            
        # 🔍 DEBUG: Print project packages clearly
        print("\n========== PROJECT PACKAGES ==========")
        print(f"Project ID: {tool_runtime_args['project_id']}")
        print(f"Packages ({len(self.project_dependencies)}):")
        for pkg in self.project_dependencies:
            print(f"  - {pkg}")
        print("======================================\n")

        


    def create_agent(self, agent_type: Literal['Frontend', 'Backend']) -> DeveloperCoderAgent:
        """
        Factory method to create a fresh agent instance for a subtask.
        
        WHY: Each subtask needs its own agent instance to avoid:
        - Shared state conflicts when running in parallel
        - Message history leaking between subtasks
        - Tool call state confusion
        
        Args:
            agent_type: "Frontend", "Backend"
            
        Returns:
            New DeveloperCoderAgent instance with shared tool call history
        """

        return DeveloperCoderAgent(
            CODING_LLM_MODEL,
            self.tool_runtime_args,
            agent_type,
            self.project.preview_url or "",
            project_dependencies=self.project_dependencies,
            shared_tool_call_history=self.shared_tool_call_history,
            file_cache=self.file_cache
            # project_structure=self.project_structure_str
        )

    async def execute_all_sequential(self) -> Dict[str, Any]:
        """
        SEQUENTIAL EXECUTION MODE: Execute all tasks one by one (slowest, safest).
        
        HOW IT WORKS:
        1. Flatten all tasks into individual execution units (same as parallel)
        2. Execute each unit ONE AT A TIME using a for loop
        3. Wait for each to complete before starting the next
        4. Track timing for each unit
        
        WHEN TO USE:
        - For performance comparison with parallel mode
        - When debugging issues (easier to trace)
        - When you want guaranteed file safety without locks
        - When system resources are limited
        
        Returns:
            Dictionary with results and execution metrics
        """
        start_time = time.time()
        print(f"\n{'='*80}")
        print(f"🐌 SEQUENTIAL EXECUTION MODE")
        print(f"{'='*80}")
        print(f"Executing {len(self.tasks)} tasks one by one (for comparison)")
        
        # Collect all execution units
        execution_units = []
        unit_descriptions = []
        
        
        for task in self.tasks:
            if task.subtasks and len(task.subtasks) > 0:
                print(f"  📦 Task '{task.instructions[:50]}...' → {len(task.subtasks)} subtasks")
                for subtask in task.subtasks:
                    execution_units.append(
                        self.execute_single_subtask(subtask, task)
                    )
                    unit_descriptions.append(f"{task.type}/{subtask.type}: {subtask.instructions[:40]}...")
            else:
                print(f"  📦 Task '{task.instructions[:50]}...' → direct execution")
                execution_units.append(
                    self.execute_task_as_subtask(task)
                )
                unit_descriptions.append(f"{task.type}: {task.instructions[:40]}...")
        
        print(f"\n🔄 Processing {len(execution_units)} units sequentially...")
        print(f"{'─'*80}\n")
        
        # Execute one by one
        successful_results = []
        failed_count = 0
        unit_timings = []
        
        for i, (unit, description) in enumerate(zip(execution_units, unit_descriptions), 1):
            unit_start = time.time()
            print(f"[{i}/{len(execution_units)}] ▶️  {description}")
            
            try:
                #print(f"Latest completed files: {self.completed_files}")
                result = await unit
                successful_results.append(result)
                unit_duration = time.time() - unit_start
                unit_timings.append(unit_duration)
                #print(f"Latest completed files: {self.completed_files_coordinator}")
                print(f"           ✅ Completed in {unit_duration:.2f}s\n")
            except Exception as e:
                failed_count += 1
                unit_duration = time.time() - unit_start
                unit_timings.append(unit_duration)
                print(f"           ❌ Failed in {unit_duration:.2f}s: {e}\n")
        
        end_time = time.time()
        duration = end_time - start_time
        
        # Calculate statistics
        avg_unit_time = sum(unit_timings) / len(unit_timings) if unit_timings else 0
        min_unit_time = min(unit_timings) if unit_timings else 0
        max_unit_time = max(unit_timings) if unit_timings else 0
        
        print(f"{'─'*80}")
        print(f"✅ SEQUENTIAL EXECUTION COMPLETE")
        print(f"{'─'*80}")
        print(f"📊 Results:")
        print(f"   • Total execution units: {len(execution_units)}")
        print(f"   • Successful: {len(successful_results)}")
        print(f"   • Failed: {failed_count}")
        print(f"   • Total time: {duration:.2f} seconds")
        print(f"   • Avg time per unit: {avg_unit_time:.2f} seconds")
        print(f"   • Min time per unit: {min_unit_time:.2f} seconds")
        print(f"   • Max time per unit: {max_unit_time:.2f} seconds")
        print(f"   • Theoretical parallel time: {max_unit_time:.2f} seconds")
        print(f"   • Speedup if parallel: {duration/max_unit_time:.2f}x")
        print(f"{'='*80}\n")

        # After all coder agents have finished, persist the aggregated architecture
        # document (if any) and stream it to the frontend.
        architecture_doc = self.tool_runtime_args.get("architecture_doc") or ""
        if architecture_doc:
            # Best-effort persist to DB; even if this fails we still stream to frontend.
            try:
                DatabaseOperations.update_architecture_doc(
                    project_id=self.tool_runtime_args["project_id"],
                    architecture_doc=architecture_doc,
                )
            except Exception as e:
                print(f"Error persisting architecture_doc: {e}")

            # Stream to frontend so it can update architecture view in real time
            try:
                self.streamer.emit_stream_event(
                    "architecture_doc",
                    {
                        "content": architecture_doc,
                    },
                )
            except Exception as e:
                print(f"Error streaming architecture_doc event: {e}")
                
        
        return {
            "results": successful_results,
            "execution_mode": "sequential",
            "total_units": len(execution_units),
            "successful": len(successful_results),
            "failed": failed_count,
            "duration_seconds": duration,
            "avg_time_per_unit": avg_unit_time,
            "min_time_per_unit": min_unit_time,
            "max_time_per_unit": max_unit_time,
            "theoretical_parallel_time": max_unit_time,
            "speedup_if_parallel": duration / max_unit_time if max_unit_time > 0 else 0,
            "unit_timings": unit_timings
        }

    async def execute_all_parallel(self) -> List[Dict[str, Any]]:
        """
        DEFAULT EXECUTION MODE: Execute all tasks and subtasks in maximum parallel.
        
        HOW IT WORKS:
        1. Flatten all tasks into individual execution units
        2. Tasks with subtasks -> execute subtasks in parallel
        3. Tasks without subtasks -> execute the task itself
        4. Run everything simultaneously with asyncio.gather()
        
        WHEN TO USE:
        - When you know tasks are independent (no file dependencies)
        - For maximum speed (fastest execution)
        - When supervisor has already ordered tasks correctly
        
        TRADE-OFFS:
        ✅ Fastest execution (everything runs at once)
        ✅ Simplest logic (no dependency resolution)
        ⚠️ Assumes no conflicts (tasks don't modify same files)
        ⚠️ No context sharing between tasks
        
        EXAMPLE:
        Tasks: [
            Task A (no subtasks) - runs directly
            Task B (3 subtasks) - 3 subtasks run in parallel
            Task C (2 subtasks) - 2 subtasks run in parallel
        ]
        Result: All 6 units execute simultaneously
        
        Returns:
            List of all task/subtask results
        """
        print(f"🚀 Executing {len(self.tasks)} tasks in maximum parallel mode")
        
        # Collect all execution units (tasks or their subtasks)
        execution_units = []
        
        for task in self.tasks:
            if task.subtasks and len(task.subtasks) > 0:
                # Task has subtasks - execute subtasks in parallel
                print(f"  Task '{task.instructions[:50]}...' → {len(task.subtasks)} subtasks")
                for subtask in task.subtasks:
                    execution_units.append(
                        self.execute_single_subtask(subtask, task)
                    )
            else:
                # Task has no subtasks - execute the task itself as a subtask
                print(f"  Task '{task.instructions[:50]}...' → direct execution")
                execution_units.append(
                    self.execute_task_as_subtask(task)
                )
        
        print(f"⚡ Launching {len(execution_units)} parallel executions...")
        
        # Execute everything in parallel
        results = await asyncio.gather(*execution_units, return_exceptions=True)
        
        # Filter out exceptions and log them
        successful_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                print(f"❌ Execution unit {i} failed: {result}")
            else:
                successful_results.append(result)
        
        print(f"✅ Completed {len(successful_results)}/{len(execution_units)} executions successfully")
        
        return successful_results
    
    async def execute_task_as_subtask(self, task: SupervisorCoderAgentTask) -> Dict[str, Any]:
        """
        Execute a task that has no subtasks as if it were a subtask.
        
        This allows tasks without subtasks to be executed using the same
        infrastructure as subtasks, enabling uniform parallel execution.
        
        HOW IT WORKS:
        1. Convert the task into a subtask-like structure
        2. Execute using the standard subtask execution flow
        3. Return result in the same format as subtask results
        
        Args:
            task: SupervisorCoderAgentTask with no subtasks
            
        Returns:
            Dictionary containing execution results
        """
        try:
            #TODO Potentially stream executing what task. 
            EMPTY_BACKEND_CONTRACT = BackendContract(
                api_endpoint="",
                request_schema="",
                response_schema="",
            )
            # ✅ Pass registry files to new agent
            # completed_files_summary = self.summarize_completed_files(
            #     self.completed_files_registry
            # )

            #Gather context for input
            context = CoderTaskInput(
                parent_instructions="",
                task_instructions=task.instructions,
                task_type=task.type,
                file_dependencies=task.context.file_dependencies,
                contract=task.contract or EMPTY_BACKEND_CONTRACT,
                task_context=task.context.task_context,
                completed_files=self.completed_files_coordinator.copy() # Pass in cumulative completed files state
            )
    
            agent = self.create_agent(task.type)
            result = await agent.ainvoke(context)

            #Track newly created files by updating completed files dict with agent files
            agent_created_files = result.completed_files
            self.completed_files_coordinator.extend(agent_created_files)
            
            # ✅ Merge agent's tool call history back into shared state
            # Agent started with a copy of shared history, now we merge its new calls back
            agent_history = agent.get_tool_call_history()
            for tool_call in agent_history:
                # Only add if not already in shared history (avoid duplicates)
                if not self._is_duplicate_in_list(tool_call, self.shared_tool_call_history):
                    self.shared_tool_call_history.append(tool_call)

            #print(f"📊 Registry now has {len(self.completed_files_coordinator)} files")
            print(f"📊 Shared tool call history has {len(self.shared_tool_call_history)} entries")
            
            return result
        except Exception as e:
            import traceback
            traceback.print_exc()  # This gives you the exact line
            raise

    async def execute_single_subtask(
        self, 
        subtask: SupervisorCoderAgentSubtask,
        parent_task: SupervisorCoderAgentTask
    ) -> Dict[str, Any]:
        """
        Execute a single subtask using the appropriate coder agent.
        
        PROCESS:
        1. Create fresh agent instance (avoids state conflicts)
        2. Gather all relevant context (instructions, dependencies, contracts)
        3. Invoke agent with context
        4. Return results including modified files
        
        CONTEXT INCLUDES:
        - Parent task instructions (high-level goal)
        - Subtask instructions (specific work)
        - File dependencies (content of files this subtask needs)
        - API contract (if this subtask creates an endpoint)
        
        Args:
            subtask: The specific subtask to execute
            parent_task: The parent task for additional context
            
        Returns:
            Dictionary containing:
            - files: Dict[file_path, content] of modified files
            - summary: Text summary of what was done
            - success: Boolean indicating if task succeeded
        """
        
      
        #TODO Potentially stream executing what task. 
        
        EMPTY_BACKEND_CONTRACT = BackendContract(
            api_endpoint="",
            request_schema="",
            response_schema="",
        )

       
        #Gather context for input
        context = CoderTaskInput(
            parent_instructions=parent_task.instructions,
            task_instructions=subtask.instructions,
            task_type=subtask.type,
            file_dependencies=subtask.context.file_dependencies,
            contract=subtask.contract or EMPTY_BACKEND_CONTRACT,
            task_context=subtask.context.task_context,
            completed_files=self.completed_files_coordinator.copy()
        )
 
        # Create a fresh agent instance for this subtask
        agent = self.create_agent(subtask.type)
        
        # Invoke the agent and get results
        result = await agent.ainvoke(context)

        #Track newly created files by updating completed files dict with agent files
        agent_created_files = result.completed_files
        self.completed_files_coordinator.extend(agent_created_files)
        
        # ✅ Merge agent's tool call history back into shared state
        # Agent started with a copy of shared history, now we merge its new calls back
        agent_history = agent.get_tool_call_history()
        for tool_call in agent_history:
            # Only add if not already in shared history (avoid duplicates)
            if not self._is_duplicate_in_list(tool_call, self.shared_tool_call_history):
                self.shared_tool_call_history.append(tool_call)

        print(f"📊 Registry now has {len(self.completed_files_coordinator)} files")
        print(f"📊 Shared tool call history has {len(self.shared_tool_call_history)} entries")
        
        # Merge architecture doc back into shared state
        updated_doc = agent.get_latest_architecture_doc()
        if updated_doc:
            self.tool_runtime_args["architecture_doc"] = updated_doc

        return result

    async def execute_task_list(self, tasks: List[SupervisorCoderAgentTask]):
        """
        Execute all tasks sequentially (tasks themselves contain parallel subtasks).
        
        HOW IT WORKS:
        1. Iterate through each high-level task
        2. For each task, execute its subtasks with dependency resolution
        3. Accumulate all results
        
        WHY SEQUENTIAL: High-level tasks often depend on each other (e.g., "Setup DB" 
        before "Create API"). The parallelism happens at the subtask level within each task.
        
        Args:
            tasks: List of SupervisorCoderAgentTask to execute
            
        Returns:
            List of results from all task executions
        """
        results = []
        
        for task in tasks:
            result = await self.execute_task_with_subtasks(task)
            results.append(result)
        
        return results
    
    async def execute_task_with_subtasks(self, task: SupervisorCoderAgentTask):
        """
        Execute a single task and all its subtasks with intelligent parallelization.
        
        ALGORITHM:
        1. Build dependency graph from file_dependencies
        2. Perform topological sort to group into "waves"
        3. Execute each wave in parallel (no dependencies within wave)
        4. After each wave, update shared context with completed files
        5. Next wave uses updated context
        
        EXAMPLE:
        Task: "Build user auth"
        - Subtask A: Create User model [no deps]
        - Subtask B: Create auth API [depends on User model]
        - Subtask C: Create login form [depends on auth API]
        
        Execution:
        Wave 1: [A] (parallel - just one task)
        Wave 2: [B] (after A completes)
        Wave 3: [C] (after B completes)
        
        Args:
            task: SupervisorCoderAgentTask with subtasks
            
        Returns:
            List of all subtask results
        """
        
        # Step 1: Analyze which subtasks depend on which files
        dependency_graph = self.build_dependency_graph(task)
        
        # Step 2: Sort subtasks into waves that respect dependencies
        execution_waves = self.topological_sort(dependency_graph)
        
        all_results = []

        for wave_index, wave in enumerate(execution_waves):
            print(f"Executing Wave {wave_index + 1} with {len(wave)} subtasks in parallel")
            
            # Execute all subtasks in this wave simultaneously
            wave_results = await asyncio.gather(*[
                self.execute_single_subtask(subtask, task)
                for subtask in wave
            ])
            all_results.extend(wave_results)
            
            # Make completed files available to next wave
            self.update_shared_context(wave_results)
        
        return all_results
    
    def build_dependency_graph(self, task: SupervisorCoderAgentTask) -> Dict[SupervisorCoderAgentSubtask, List[SupervisorCoderAgentSubtask]]:
        """
        Build a dependency graph showing which subtasks depend on which other subtasks.
        
        HOW IT WORKS:
        1. For each subtask, look at its file_dependencies
        2. Find which OTHER subtask creates/modifies each dependency file
        3. Record that relationship: subtask -> [list of subtasks it depends on]
        
        EXAMPLE:
        Subtask A creates: models/User.ts
        Subtask B depends on: models/User.ts
        Result: graph[B] = [A]  (B depends on A)
        
        Args:
            task: Task containing subtasks to analyze
            
        Returns:
            Dictionary mapping each subtask to its list of dependency subtasks
        """
        graph = {}
        
        for subtask in task.subtasks:
            dependencies = []
            
            # Check each file this subtask needs
            for dep_file in subtask.context.file_dependencies:
                # Find which subtask creates this file
                creating_subtask = self.find_creating_subtask(dep_file, task.subtasks)
                if creating_subtask:
                    dependencies.append(creating_subtask)
            
            graph[subtask] = dependencies
        
        return graph
    
    def find_creating_subtask(
        self, 
        file_path: str, 
        all_subtasks: List[SupervisorCoderAgentSubtask]
    ) -> Optional[SupervisorCoderAgentSubtask]:
        """
        Find which subtask is responsible for creating/modifying a given file.
        
        HEURISTIC: We infer file creation from the subtask's instructions and type.
        - If instructions mention the file path
        - Or if the file matches the subtask's domain (e.g., Backend creates API files)
        
        WHY HEURISTIC: The supervisor doesn't explicitly tell us which files each
        subtask will create, so we infer from context.
        
        IMPROVEMENT: Could be enhanced by having subtasks declare output files explicitly.
        
        Args:
            file_path: Path to the file we're looking for
            all_subtasks: List of all subtasks to search through
            
        Returns:
            The subtask that creates this file, or None if not found
        """
        for subtask in all_subtasks:
            # Check if file path is mentioned in instructions
            if file_path in subtask.instructions:
                return subtask
            
            # Check if this is likely created by this subtask based on type
            # e.g., "api/" paths are Backend, "components/" are Frontend
            if self._matches_subtask_domain(file_path, subtask):
                return subtask
        
        return None
    
    def _matches_subtask_domain(self, file_path: str, subtask: SupervisorCoderAgentSubtask) -> bool:
        """
        Check if a file path matches the domain of a subtask.
        
        RULES:
        - Backend subtasks create: api/, lib/, models/, migrations/
        - Frontend subtasks create: components/, pages/, hooks/, styles/
        - Fullstack can create either
        
        Args:
            file_path: Path to check
            subtask: Subtask to check against
            
        Returns:
            True if file path matches subtask's domain
        """
        backend_paths = ['api/', 'lib/', 'models/', 'migrations/', 'supabase/']
        frontend_paths = ['components/', 'pages/', 'app/', 'hooks/', 'styles/']
        
        if subtask.type == "Backend":
            return any(file_path.startswith(path) for path in backend_paths)
        elif subtask.type == "Frontend":
            return any(file_path.startswith(path) for path in frontend_paths)
        else:  # Fullstack
            return True  # Can match anything
    
    def topological_sort(self, graph: Dict[SupervisorCoderAgentSubtask, List[SupervisorCoderAgentSubtask]]) -> List[List[SupervisorCoderAgentSubtask]]:
        """
        Sort subtasks into "waves" that can execute in parallel while respecting dependencies.
        
        ALGORITHM (Kahn's algorithm variant):
        1. Start with all tasks that have no dependencies (Wave 1)
        2. Remove those tasks from the graph
        3. Find tasks whose dependencies are now all satisfied (Wave 2)
        4. Repeat until all tasks are scheduled
        5. If we can't find any tasks but graph isn't empty -> circular dependency
        
        EXAMPLE:
        Graph: {A: [], B: [A], C: [A], D: [B, C]}
        Wave 1: [A] (no dependencies)
        Wave 2: [B, C] (only depend on A, which is complete)
        Wave 3: [D] (depends on B and C, both complete)
        
        Args:
            graph: Dependency graph from build_dependency_graph()
            
        Returns:
            List of waves, where each wave is a list of subtasks that can run in parallel
            
        Raises:
            Exception: If circular dependency detected
        """
        waves = []
        remaining = set(graph.keys())  # Subtasks not yet scheduled
        completed = set()  # Subtasks already scheduled
        
        while remaining:
            # Find all tasks whose dependencies are satisfied
            current_wave = [
                task for task in remaining
                if all(dep in completed for dep in graph[task])
            ]
            
            # If no tasks can run, we have a circular dependency
            if not current_wave:
                raise Exception(
                    f"Circular dependency detected! Remaining tasks: "
                    f"{[t.instructions[:50] for t in remaining]}"
                )
            
            waves.append(current_wave)
            completed.update(current_wave)
            remaining -= set(current_wave)
        
        return waves
    
    
    def get_dependency_contents(self, subtask: SupervisorCoderAgentSubtask) -> Dict[str, str]:
        """
        Retrieve the content of files this subtask depends on.
        
        HOW IT WORKS:
        1. Look at subtask's file_dependencies list
        2. For each dependency, check if it's in completed_files
        3. If yes, include its content in the returned dict
        4. If no, it will be read from disk by the agent
        
        WHY: This shares context between subtasks efficiently. If Wave 1 creates
        User.ts, Wave 2 subtasks that depend on it get the content directly without
        reading from disk.
        
        Args:
            subtask: Subtask to get dependencies for
            
        Returns:
            Dictionary mapping file paths to their contents
        """
        deps = {}
        for file_path in subtask.context.file_dependencies:
            if file_path in self.completed_files:
                deps[file_path] = self.completed_files[file_path]
        return deps
    
    def update_shared_context(self, results: List[Dict[str, Any]]):
        """
        Update the shared completed_files context with newly created/modified files.
        
        HOW IT WORKS:
        1. Each result contains a 'files' dict of file_path -> content
        2. Merge all those files into self.completed_files
        3. Later waves can access this content via get_dependency_contents()
        
        EXAMPLE:
        Wave 1 Result: {"files": {"models/User.ts": "export class User {...}"}}
        After update: self.completed_files["models/User.ts"] = "export class User {...}"
        Wave 2 Subtask: Can now access User.ts content without disk I/O
        
        Args:
            results: List of result dictionaries from execute_single_subtask
        """
        for result in results:
            # Extract created/modified files from result
            if 'files' in result:
                for file_path, content in result['files'].items():
                    self.completed_files[file_path] = content
                    print(f"Added {file_path} to shared context ({len(content)} chars)")
    
    def snapshot_completed_files(self) -> dict[str, str]:
        """
        Create a read-only snapshot of completed files
        to pass into an agent execution. Ideal for parallel execution.
        """
        return {
            path: cf.content
            for path, cf in self.completed_files.items()
        }

    def _is_duplicate_in_list(
        self, 
        tool_call: ToolCallHistoryObject, 
        history: List[ToolCallHistoryObject]
    ) -> bool:
        """
        Check if a tool call already exists in the history list.
        
        Args:
            tool_call: Tool call to check
            history: List of tool call history objects
            
        Returns:
            True if duplicate found, False otherwise
        """
        normalized_new_args = self._normalize_args(tool_call.tool_args)
        for existing_call in history:
            if existing_call.tool_name == tool_call.tool_name:
                normalized_existing_args = self._normalize_args(existing_call.tool_args)
                if normalized_new_args == normalized_existing_args:
                    return True
        return False
    
    def _normalize_args(self, args: dict[str, Any]) -> str:
        """
        Normalize tool arguments for comparison (handles dict ordering, etc.).
        Converts to JSON string for consistent comparison.
        """
        import json
        try:
            return json.dumps(args, sort_keys=True)
        except (TypeError, ValueError):
            return str(args)
    
    def summarize_completed_files(
        self,
        completed_files: dict[str, "CoderCompletedFile"] | dict[str, str]
    ) -> list[dict[str, str]]:
        f"""
        Convert completed_files into an LLM-readable summary.
        No source code included – path + purpose only.

        :Returns:
            List of objects with fields path and purpose.
        """
        summaries = []

        for file_path, file_obj in completed_files.items():
            # Handle both raw strings and structured objects
            if hasattr(file_obj, "file_purpose"):
                purpose = file_obj.file_purpose
            else:

                purpose = "Previously created file used by other parts of the system"

            summaries.append({
                "path": file_path,
                "purpose": purpose
            })

        return summaries