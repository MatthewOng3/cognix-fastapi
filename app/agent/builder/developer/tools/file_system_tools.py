from __future__ import annotations

import json
from typing import List

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agent.utils import load_prompt
from app.services.github.repo_manager import RepoManager
from app.services.pinecone.types import FileMetadataToolArgs
from app.services.pinecone.vector import  vec_fetch_records, vec_search_by_dependency, vec_search_file_metadata


def normalize_llm_param(param):
    """Normalize LLM parameters: convert empty strings to None for proper handling."""
    if param == "" or param is None:
        return None
    return param

def extract_imports(content: str) -> list[str]:
    import re
    pattern = r"from\s+['\"](@/[^'\"]+)['\"]"
    matches = re.findall(pattern, content)
    return [m.replace("@/", "src/") for m in matches]

@tool()
def directory_exists(directory_path: str, config: RunnableConfig) -> str:
    """Check if a directory exists in the repository.

    Args:
    ----
        directory_path: Path to the directory (relative to repo root)

    Returns: String indicating whether the directory exists or not

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        exists = repo_manager.directory_exists(directory_path)

        if exists:
            return f"Directory '{directory_path}' exists in the repository."
        return f"Directory '{directory_path}' does not exist in the repository."

    except Exception as e:
        print("Error (directory_exists)", e)
        return f"Unable to check if directory {directory_path} exists. Assume it doesn't. Error: {e!s}"


@tool()
def file_exists(file_path: str, config: RunnableConfig) -> str:
    """Check if a file exists before creating or editing it.

    Use this tool to verify file existence before attempting operations.
    Essential for avoiding errors when deciding between create_file vs edit_file.

    Args:
    ----
        file_path: Path to the file (relative to repo root, e.g. "src/components/Button.tsx")

    Returns: Clear confirmation of file existence status

    Example Usage:
    - Before creating: Check if "src/app/page.tsx" doesn't exist
    - Before editing: Verify "src/components/ui/button.tsx" exists

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        exists = repo_manager.file_exists(file_path)

        if exists:
            return f"File '{file_path}' exists in the repository."
        return f"File '{file_path}' does not exist in the repository."

    except Exception as e:
        print("Error (file_exists)", e)
        return f"Unable to check if file {file_path} exists. Assume it doesn't. Error: {e!s}"


@tool()
def read_file(
    file_path: str,
    config: RunnableConfig,
    start_line: int | None = None,
    end_line: int | None = None,
    around_line: int | None = None,
    context_lines: int = 10,
    show_line_numbers: bool = True,
    max_lines: int | None = None,
) -> str:
    """Read the complete contents of a specific file.

    Use this tool ONLY when you need the exact implementation details of an 
    existing file in order to write accurate task instructions — for example,
    when a task requires modifying a specific function, extending an existing 
    component, or referencing exact export names that aren't visible in the 
    initial context or architecture document.

    DO NOT use this tool to:
    - Explore or understand the general codebase structure (use project_structure instead)
    - Read boilerplate files (src/app/page.tsx, src/app/layout.tsx, src/app/globals.css,
    src/components/ui/*) — these contain only template code irrelevant to planning
    - Verify a file exists (use project_structure instead)
    - Build familiarity with the codebase before planning

    The project_structure and architecture_document already give you everything
    needed to plan tasks for most requests. Only call this when you can complete
    this sentence: "I need to read [file] because my task instructions must 
    reference [specific detail] that I cannot find anywhere else."
    
    Args:
    ----
        file_path: Path to the file (e.g. "src/app/layout.tsx", "src/components/ui/button.tsx")
        start_line: Read from specific line (useful for large files)
        end_line: Read until specific line (useful for large files)
        around_line: Read around specific line number (good for understanding context)
        context_lines: Lines of context around target line (default: 10)
        show_line_numbers: Include line numbers (default: True, helpful for editing)
        max_lines: Limit output length for very large files

    Returns: File content with line numbers for easy reference

    Example Usage:
    - Read entire file: read_file("src/app/page.tsx")
    - Read specific section: read_file("src/lib/utils.ts", start_line=50, end_line=100)
    - Check around function: read_file("src/components/Button.tsx", around_line=25)

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        # Guard: don't read directories
        if repo_manager.directory_exists(file_path):
            return f"Error: '{file_path}' is a directory, not a file. Use get_files() to list its contents."
        
        if not repo_manager.file_exists(file_path):
            return f"Error: '{file_path}' does not exist."
            
        # Normalize LLM parameters (convert empty strings to None)
        start_line = normalize_llm_param(start_line)
        end_line = normalize_llm_param(end_line)
        around_line = normalize_llm_param(around_line)
        max_lines = normalize_llm_param(max_lines)

        # If no line parameters specified, use legacy behavior
        if all(param is None for param in [start_line, end_line, around_line, max_lines]):
            content = repo_manager.read_file(file_path)
            if show_line_numbers:
                lines = content.split("\n")
                numbered_lines = [f"{i+1:4d}→{line}" for i, line in enumerate(lines)]
                return "\n".join(numbered_lines)
            return content

        # Use enhanced line reading
        result = repo_manager.read_file_lines(
            file_path=file_path,
            start_line=start_line,
            end_line=end_line,
            around_line=around_line,
            context_lines=context_lines,
            show_line_numbers=show_line_numbers,
            max_lines=max_lines,
        )

        if "error" in result:
            return f"Error: {result['error']}"

        return result["content"]

    except Exception as e:
        print("Read File Error: ", e)
        return "Error: This file does not exist."


@tool()
def get_files(directory: str, config: RunnableConfig):
    """List all files in a directory to understand project structure and organization.

    Use this tool to explore the codebase organization, find files to modify,
    or understand how a project is structured. Essential for navigation and discovery.

    Args:
    ----
        directory: Directory path to explore (empty string "" for root, "src" for src folder)

    Returns: List of all files in the directory with their paths

    Example Usage:
    - Explore root: get_files("")
    - Check components: get_files("src/components")
    - Browse pages: get_files("src/app")
    - View utilities: get_files("src/lib")

    """
    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    return repo_manager.get_files_in_directory(directory, True)


@tool()
def search_codebase(query: str, k: int, config: RunnableConfig):
    """Search codebase using natural language to find relevant code patterns and implementations.

    Use this tool to find existing code patterns, similar implementations, or understand
    how certain features are built. Great for discovering project conventions and reusable code.

    Args:
    ----
        query: Natural language description (e.g. "authentication logic", "button components", "database queries")
        k: Number of results to return (typically 5-10 for good coverage)

    Returns: JSON with matching code chunks, file paths, and context

    Example Usage:
    - Find patterns: search_codebase("form validation with zod", 5)
    - Discover components: search_codebase("shadcn ui button usage", 8)
    - Understand auth: search_codebase("user authentication flow", 6)

    """
    result = vec_search_file_metadata(config["configurable"]["user_id"], config["configurable"]["project_id"], query, k)
    return json.dumps(result)


@tool()
def create_file(file_path: str, content: str, purpose: str, features: List[str], keywords: List[str], config: RunnableConfig) -> str:
    """Create a new file with specified content. Only use for NEW files that don't exist.
    
    Use this tool to create new components, pages, utilities, or any new code files.
    Always check file_exists() first to avoid errors. Use edit_file() for existing files.

    Args:
    ----
        file_path: Path with extension (e.g. "src/components/UserProfile.tsx", "src/lib/auth.ts")
        content: Complete file content including imports, exports, and proper formatting
        purpose: One or two sentences describing what this file does and why it exists.
            Examples:
                - "User registration form component with email/password validation and error handling"
                - "Authentication utility functions for JWT token management and session handling"
                - "API route handler for user profile updates with image upload support"
            Focus on WHAT the file does and its main responsibility.
        
        features: High-level product features this file supports (2-5 features).
            Think: What would a product manager call these features?
            Examples:
            - ["authentication", "user-onboarding"] for a registration form
            - ["payments", "subscriptions"] for a Stripe integration
            - ["analytics", "dashboard"] for a metrics display component
            Use lowercase with hyphens for multi-word features.
        
        keywords: 5-10 searchable terms a developer would use to find this file.
            Include:
            - File/component name variations ("register", "registration", "signup")
            - Main technologies used ("react-hook-form", "zod", "supabase")
            - Key functionality ("validation", "form", "authentication")
            - Related concepts ("email", "password", "user")
            Examples: ["register", "signup", "form", "validation", "email", "password", "auth"]
    Returns:
    -------
        Success confirmation with linting results

    Example Usage:
    -------------
        create_file(
            file_path="src/components/RegisterForm.tsx",
            content="import React from 'react'...",
            purpose="User registration form with email/password validation and OAuth integration",
            features=["authentication", "user-onboarding", "oauth"],
            keywords=["register", "signup", "form", "validation", "email", "password", "google", "github"]
        )

    Best Practices:
    - Include proper TypeScript types
    - Add necessary imports
    - Follow project file structure conventions
    - Use appropriate file extensions (.tsx for React, .ts for utilities)

    """
    print(f"[create_file_tool] Called with file_path={file_path}")
    
    if file_path in FORBIDDEN_FILES:
        return f"You are NOT allowed to modify {file_path} directly"
    if file_path.lower().endswith(".sql"):
        return "Use the `create_supabase_migration` tool instead for creating a Supabase migration file"
    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    if repo_manager.file_exists(file_path):
        return "Error: This file already exists. Use the edit_file tool instead."
    dependencies = extract_imports(content)
    print(f"Creating file: {file_path} with dependencies: {dependencies}")
    repo_manager.create_file(file_path, content, FileMetadataToolArgs(file_path=file_path, purpose=purpose, features=features, keywords=keywords, content=content, dependencies=dependencies))
    lint_result, lint_logs, _ = repo_manager.lint_file(file_path)

    if not lint_result:
        print(f"Type checking failed for file {file_path}. {lint_logs}")
    return f"Created file<file_path>{file_path}</file_path><eslint_logs>{lint_logs}</eslint_logs>"


@tool()
def edit_file(
    file_path: str,
    content: str,
    purpose: str, features: List[str], keywords: List[str], 
    config: RunnableConfig
) -> str:
    """
    Edit an existing file by replacing its entire content with new content.

    Use this tool to modify existing files. The research agent will provide you with
    the file's current metadata (purpose, features, keywords). You MUST provide these
    parameters in every edit_file call - use the current values if unchanged, or update
    them if your changes significantly alter what the file does.

    Args:
    ----
        file_path: Path to existing file (e.g. "src/components/Button.tsx")
        
        content: Complete new file content including all existing code plus your changes.
            Must include all imports, exports, and complete implementation.
        
        purpose: One or two sentences describing what this file does and why it exists.
            - If making a MINOR change (bug fix, styling, small refactor):
              → Provide the SAME purpose the research agent gave you
            - If making a MAJOR change (adding new features, changing core functionality):
              → UPDATE the purpose to reflect the new capabilities
            
            Examples:
            - Minor edit: "User registration form with email/password validation" (unchanged)
            - Major edit: "User registration form with email/password validation and OAuth integration" (updated)
        
        features: High-level product features this file supports (2-5 features).
            Think: What would a product manager call these features?
            - If making a MINOR change: Provide the SAME features list
            - If adding new functionality: ADD new features to the list
            
            Examples:
            - Minor edit: ["authentication", "user-onboarding"] (unchanged)
            - Major edit: ["authentication", "user-onboarding", "oauth"] (added oauth)
            
            Use lowercase with hyphens for multi-word features.
        
        keywords: 5-10 searchable terms a developer would use to find this file.
            - If making a MINOR change: Provide the SAME keywords
            - If adding new technologies/concepts: ADD relevant keywords
            
            Include:
            - File/component name variations ("register", "registration", "signup")
            - Main technologies used ("react-hook-form", "zod", "supabase")
            - Key functionality ("validation", "form", "authentication")
            - Related concepts ("email", "password", "user")
            
            Examples:
            - Minor edit: ["register", "signup", "form", "validation"] (unchanged)
            - Major edit: ["register", "signup", "form", "validation", "google", "github", "oauth"] (added OAuth keywords)

    Returns: Success confirmation with linting results

    Example Usage:
    1. Read file: read_file("src/components/Button.tsx")
    2. Understand current content and structure
    3. Edit file: edit_file("src/components/Button.tsx", updated_content)
    
    Workflow:
    ---------
        1. Research agent retrieves the file with its current metadata
        2. You review the file content and current metadata
        3. Make your changes to the content
        4. Decide if metadata should be updated based on the changes
        5. Call edit_file with updated content and appropriate metadata

    When to UPDATE metadata:
    ------------------------
        ✅ Adding major new functionality (e.g., OAuth to login form)
        ✅ Changing file's primary purpose (e.g., utility → hook)
        ✅ Adding new integrations (e.g., Stripe payment processing)
        ✅ Introducing new technologies (e.g., adding WebSocket support)

    When to KEEP SAME metadata:
    ---------------------------
        ✅ Bug fixes that don't change behavior
        ✅ Styling or formatting changes
        ✅ Performance optimizations
        ✅ Refactoring without adding features
        ✅ Fixing TypeScript errors
        ✅ Updating dependencies versions
        
    Example Usage:
    --------------
        # MINOR EDIT (bug fix - keep same metadata)
        # Research agent provided: purpose="Button component", features=["ui"], keywords=["button"]
        
        edit_file(
            file_path="src/components/Button.tsx",
            content="import React from 'react'...",  # Fixed hover state bug
            purpose="Reusable button component with variants",  # ← Same as before
            features=["ui-components"],                         # ← Same as before
            keywords=["button", "click", "primary"]             # ← Same as before
        )
        
        # MAJOR EDIT (adding OAuth - update metadata)
        # Research agent provided: purpose="Login form", features=["auth"], keywords=["login", "email"]
        
        edit_file(
            file_path="src/components/LoginForm.tsx",
            content="import React from 'react'...",  # Added Google/GitHub OAuth
            purpose="Login form with email/password and OAuth integration",  # ← Updated!
            features=["authentication", "oauth", "user-onboarding"],        # ← Added oauth!
            keywords=["login", "email", "password", "google", "github", "oauth", "social"]  # ← Added OAuth keywords!
        )

    Best Practices:
    ---------------
        - Always read the file first to understand current content
        - Review the current metadata provided by the research agent
        - Preserve existing imports, exports, and structure
        - Make minimal, focused changes to achieve the goal
        - Maintain consistent code style and formatting
        - Include proper TypeScript types and error handling
        - When in doubt about metadata, keep it the same (minor changes are more common)
    """
    print(f"[edit_file_tool] Called with file_path={file_path}")
    if file_path in FORBIDDEN_FILES:
        return f"You are NOT allowed to modify {file_path} directly"
    if file_path.lower().endswith(".sql"):
        return "Use the `edit_supabase_migration` tool for editing a Supabase migration file"

    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    if not repo_manager.file_exists(file_path):
        return f"Error: The file {file_path} does not exist. Use the create_file tool instead."

    print(f"Editing file: {file_path}")
    dependencies = extract_imports(content)
    print(f"Dependencies: {dependencies}")
    repo_manager.edit_file(file_path, content, FileMetadataToolArgs(file_path=file_path, purpose=purpose, features=features, keywords=keywords, content=content, dependencies=dependencies))
    lint_result, lint_logs, _ = repo_manager.lint_file(file_path)
    if not lint_result:
        print(f"Type checking failed for file {file_path}. Logs:\n{lint_logs}")
    return f"Edited file<file_path>{file_path}</file_path><eslint_logs>{lint_logs}</eslint_logs>"


@tool()
def enhanced_edit_file(
    file_path: str,
    config: RunnableConfig,
    line_number: int | None = None,
    start_line: int | None = None,
    end_line: int | None = None,
    insert_at_line: int | None = None,
    append_after_line: int | None = None,
    new_content: str | None = None,
    preserve_indentation: bool = True,
) -> str:
    """Enhanced file editing tool with line-based operations.

    Args:
    ----
        file_path: Path to the file (relative to repo root)
        line_number: Edit specific line number
        start_line: Edit range start line
        end_line: Edit range end line
        insert_at_line: Insert new content at this line
        append_after_line: Append new content after this line
        new_content: Content for line-based operations
        preserve_indentation: Auto-match indentation (default: True)

    Returns: Success/error message with operation details

    """
    if file_path in FORBIDDEN_FILES:
        return f"You are NOT allowed to modify {file_path} directly"
    if file_path.lower().endswith(".sql"):
        return "Use the `edit_supabase_migration` tool for editing a Supabase migration file"

    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    if not repo_manager.file_exists(file_path):
        return f"Error: The file {file_path} does not exist. Use the create_file tool instead."

    # Line-based editing
    result = repo_manager.edit_file_lines(
        file_path=file_path,
        line_number=normalize_llm_param(line_number),
        start_line=normalize_llm_param(start_line),
        end_line=normalize_llm_param(end_line),
        insert_at_line=normalize_llm_param(insert_at_line),
        append_after_line=normalize_llm_param(append_after_line),
        new_content=new_content,  # Don't normalize this - empty content might be intentional
        preserve_indentation=preserve_indentation,
    )

    if not result.get("success", False):
        return f"Error: {result.get('error', 'Unknown error')}"

    # Run lint on the modified file
    lint_result, lint_logs, _ = repo_manager.lint_file(file_path)
    if not lint_result:
        print(f"Type checking failed for file {file_path}. Logs:\n{lint_logs}")

    operation = result.get("operation", "edit")
    lines_modified = result.get("lines_modified", "unknown")

    return f"Successfully {operation} file<file_path>{file_path}</file_path> (lines: {lines_modified})<eslint_logs>{lint_logs}</eslint_logs>"


@tool()
def delete_file(file_path: str, config: RunnableConfig) -> str:
    """Use this tool to delete a file."""
    if file_path in FORBIDDEN_FILES:
        return f"You are NOT allowed to modify {file_path} directly"
    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    repo_manager.delete_file(file_path)
    print(f"Deleting file: {file_path}")
    return f"Deleted file<file_path>{file_path}</file_path>"


@tool()
def search_files(
    config: RunnableConfig,
    pattern: str | None = None,
    name: str | None = None,
    extension: str | None = None,
    directory: str | None = None,
    recursive: bool | None = True,
    case_sensitive: bool = False,
    max_results: int = 100,
) -> str:
    """Find files by name, pattern, or extension to understand project structure.

    Use this tool to discover existing files, understand project organization,
    and find files that need modification or files to reference for patterns.

    Args:
    ----
        pattern: Glob pattern (e.g. "*.tsx", "**/*button*", "src/components/*.ts")
        name: Part of filename (e.g. "button", "auth", "dashboard")
        extension: File type (e.g. "tsx", "ts", "css", "md")
        directory: Specific folder (e.g. "src/components", "src/app")
        recursive: Search subdirectories (default: True)
        case_sensitive: Exact case matching (default: False)
        max_results: Limit results (default: 100)

    Returns: JSON list of matching file paths

    Example Usage:
    - Find components: search_files(pattern="src/components/*.tsx")
    - Find pages: search_files(directory="src/app", extension="tsx")
    - Find specific files: search_files(name="button")
    - Find configs: search_files(extension="json", directory=".")

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        result = repo_manager.search_files(
            pattern=normalize_llm_param(pattern),
            name=normalize_llm_param(name),
            extension=normalize_llm_param(extension),
            directory=normalize_llm_param(directory),
            recursive=recursive,
            case_sensitive=case_sensitive,
            max_results=max_results,
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        print("Search Files Error: ", e)
        return json.dumps({"error": f"Search failed: {e!s}"})


@tool()
def search_content(
    query: str,
    config: RunnableConfig,
    file_pattern: str | None = None,
    directory: str | None = None,
    regex: bool = False,
    case_sensitive: bool = False,
    context_lines: int = 2,
    max_results: int = 50,
    files_only: bool = False,
) -> str:
    """Search for specific code patterns, functions, or text within file contents.

    Use this tool to find where specific code is implemented, locate function definitions,
    or find usage patterns. Essential for understanding existing code before making changes.
    
    Args:
    ----
        query: Code or text to find (e.g. "function createUser", "useState", "export default")
        file_pattern: File types to search (e.g. "*.tsx", "**/*.ts")
        directory: Folder to search (e.g. "src/components", "src/app")
        regex: Use regex patterns (default: False, use plain text)
        case_sensitive: Exact case matching (default: False)
        context_lines: Lines around matches for context (default: 2)
        max_results: Limit results (default: 50)
        files_only: Just file paths, not content (default: False)

    Returns: JSON with file paths, line numbers, and code context

    Example Usage:
    - Find function: search_content("function handleSubmit")
    - Find imports: search_content("import { Button }", file_pattern="*.tsx")
    - Find hooks: search_content("useState", directory="src/components")
    - Find API calls: search_content("fetch(", file_pattern="**/*.ts")

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        result = repo_manager.search_content(
            query=query,
            file_pattern=normalize_llm_param(file_pattern),
            directory=normalize_llm_param(directory),
            regex=regex,
            case_sensitive=case_sensitive,
            context_lines=context_lines,
            max_results=max_results,
            files_only=files_only,
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        print("Search Content Error: ", e)
        return json.dumps({"error": f"Content search failed: {e!s}"})


@tool()
def search_symbols(
    symbol_name: str,
    config: RunnableConfig,
    symbol_type: str = "any",
    language: str | None = None,
    directory: str | None = None,
    definition_only: bool = False,
    max_results: int = 50,
) -> str:
    """Language-aware symbol search tool.

    Args:
    ----
        symbol_name: Name of symbol to search for
        symbol_type: Type of symbol ("function", "class", "variable", "import", "any")
        language: Programming language ("python", "javascript", "typescript", or None for all) (optional)
        directory: Limit search to specific directory (optional)
        definition_only: Find only definitions, not usages (default: False)
        max_results: Maximum number of results (default: 50)

    Returns: JSON string with symbol search results

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        result = repo_manager.search_symbols(
            symbol_name=symbol_name,
            symbol_type=symbol_type,
            language=normalize_llm_param(language),
            directory=normalize_llm_param(directory),
            definition_only=definition_only,
            max_results=max_results,
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        print("Search Symbols Error: ", e)
        return json.dumps({"error": f"Symbol search failed: {e!s}"})


@tool()
def validate_code(file_path: str, config: RunnableConfig) -> str:
    """Quickly validate TypeScript/JavaScript code without running full build.

    Use this tool after editing files to catch syntax errors, type issues, or linting
    problems immediately. Much faster than full compilation for quick validation.

    Args:
    ----
        file_path: Path to file to validate (e.g. "src/components/Button.tsx")

    Returns: Validation results with any errors or warnings

    Example Usage:
    - After editing: validate_code("src/app/page.tsx")
    - Before committing: validate_code("src/components/NewFeature.tsx")

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        if not repo_manager.file_exists(file_path):
            return f"Error: File {file_path} does not exist"

        lint_result, lint_logs, _ = repo_manager.lint_file(file_path)
        if lint_result:
            return f"✅ File {file_path} validation passed"
        else:
            return f"❌ Validation issues in {file_path}:\n{lint_logs}"
    except Exception as e:
        return f"Error validating {file_path}: {e!s}"


@tool()
def get_project_structure(config: RunnableConfig, depth: int = 2) -> str:
    """Get an overview of the project's directory structure and organization.

    Use this tool at the beginning to understand how the project is organized,
    find key directories, and understand the codebase layout before making changes.

    Args:
    ----
        depth: How deep to explore directories (default: 2 levels)

    Returns: Tree-like structure showing project organization

    Example Usage:
    - Initial exploration: get_project_structure()
    - Deeper dive: get_project_structure(depth=3)

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        # Get a structured view of the project
        structure = []
    
        def explore_directory(path: str, current_depth: int):
            if current_depth > depth:
                return

            try:
                files = repo_manager.get_files_in_directory(path, True)
                for file in files[:20]:  # Limit to prevent overwhelming output
                    if repo_manager.directory_exists(f"{path}/{file}" if path else file):
                        structure.append("  " * current_depth + f"📁 {file}/")
                        explore_directory(f"{path}/{file}" if path else file, current_depth + 1)
                    else:
                        structure.append("  " * current_depth + f"📄 {file}")
            except:
                pass

        explore_directory("", 0)
        return "Project Structure:\n" + "\n".join(structure[:100])  # Limit output
    except Exception as e:
        return f"Error getting project structure: {e!s}"
    

@tool()
def check_dependencies(package_names: list[str], config: RunnableConfig) -> str:
    """Check if specific packages are installed and get their versions.

    Use this tool before installing dependencies to avoid duplicates, or to verify
    that required packages are available before using them in code.

    Args:
    ----
        package_names: List of package names to check (e.g. ["react", "next", "@types/node"])

    Returns: Status of each package with version info

    Example Usage:
    - Before install: check_dependencies(["@tanstack/react-query", "zod"])
    - Verify deps: check_dependencies(["react", "typescript"])

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]

        # Try to read package.json to check installed packages
        if repo_manager.file_exists("package.json"):
            package_json_content = repo_manager.read_file("package.json")
            import json
            package_data = json.loads(package_json_content)

            dependencies = {**(package_data.get("dependencies", {})), **(package_data.get("devDependencies", {}))}

            results = []
            for pkg in package_names:
                if pkg in dependencies:
                    results.append(f"✅ {pkg} - installed (v{dependencies[pkg]})")
                else:
                    results.append(f"❌ {pkg} - not installed")

            return "\n".join(results)
        else:
            return "❌ package.json not found"

    except Exception as e:
        return f"Error checking dependencies: {e!s}"

@tool()
def get_seo_instructions(config: RunnableConfig) -> str:
    """
    :Description:
        Retrieves SEO optimization instructions for the current frontend page.
        Call this tool BEFORE creating or editing any public-facing Next.js page file
        that requires search engine visibility.

        When to call:
        - The current task involves a public-facing route (marketing, blog, product, listing, job posting, etc.)
        - The supervisor has marked this page as requiring SEO

        When NOT to call:
        - Auth-gated or user-specific pages (dashboard, settings, account, checkout)
        - API routes or server-only files
        - Pages explicitly marked as noindex by the supervisor

        Returns a full set of rules covering rendering strategy, metadata, semantic HTML,
        images, JSON-LD structured data, Core Web Vitals, and a final answer checklist.
        Apply every applicable rule from the returned instructions to the file you are creating or editing.
    """
    try:
        seo_prompt = load_prompt("builder/developer/seo_prompt_v2.txt")
        return seo_prompt
    except Exception as e:
        return f"Error retrieving SEO instructions : {e!s}"

@tool()
def get_impacted_files(file_paths: List[str], config: RunnableConfig) -> str:
    """
    Find all files that import or are imported by the given files.
    
    Use this only when updating or refactoring existing files to ensure all
    impacted files are included in the task context. For example if user wants to update a feature or improve
    an aspect of their application.

    Args:
        file_paths: List of files being changed (e.g. ["src/components/ProjectCard.tsx"])

    Returns: JSON with dependents (files that import these) and dependencies (files these import)
    """
    try:
        project_id = config["configurable"]["project_id"]
        user_id = config["configurable"]["user_id"]
        
        dependents = []
        dependencies = []
        
        for file_path in file_paths:
            # Direction 1: Who imports this file?
            # Searches through all vector records for metadata records where file_path is a dependency in
            results = vec_search_by_dependency(user_id, project_id, file_path)
            dependents.extend(results)
            
        # Direction 2: What does this file import?
        # Fetch the seed file's own record by searching for its exact file path
        # Also grab the dependencies OF the seed files from their own vector records
        seed_records = vec_fetch_records(user_id, project_id, file_paths)
        for record in seed_records:
            dependencies.extend(record.get("dependencies", []))

        all_impacted = list(
            set([r["file_path"] for r in dependents] + dependencies) - set(file_paths)
        )

        result = {
            "seed_files": file_paths,
            "files_that_import_seeds": list(set([r["file_path"] for r in dependents])),
            "files_seeds_import": list(set(dependencies)),
            "all_impacted": all_impacted
        }

        print("[get_impacted_files]", json.dumps(result, indent=2))
        return json.dumps(result, indent=2)

    except Exception as e:
        return json.dumps({"error": str(e)})

FORBIDDEN_FILES = [
    "README.md",
    "package.json",
    "package-lock.json",

]

