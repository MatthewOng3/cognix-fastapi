from __future__ import annotations

import json

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.services.github.repo_manager import RepoManager
from app.services.pinecone.vector import vec_search_file_metadata


def normalize_llm_param(param):
    """Normalize LLM parameters: convert empty strings to None for proper handling."""
    if param == "" or param is None:
        return None
    return param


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
    - Before editing: Verify "components/ui/button.tsx" exists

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
    """Read file contents to understand code structure and make informed edits.

    Use this tool to examine files before editing, understand existing code patterns,
    and gather context for implementing changes. Essential for maintaining code quality.

    Args:
    ----
        file_path: Path to the file (e.g. "src/app/layout.tsx", "components/ui/button.tsx")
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
    - Check around function: read_file("components/Button.tsx", around_line=25)

    """
    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]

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
    """
    List all files in a DIRECTORY (not a file) to understand project structure
    and organization.

    IMPORTANT RULES:
    - The `directory` argument MUST be a folder path, not a file path.
    - NEVER pass a path that ends with a file extension (e.g. .ts, .tsx, .js, .json).
    - If you know a file path, REMOVE the filename and pass its parent directory.
    - If unsure, pass the closest parent directory.

    Use this tool to:
    - Explore folder contents
    - Discover available files before opening or modifying them
    - Understand project structure

    ❌ INVALID EXAMPLES (do NOT do this):
    - get_files("src/app/components/ui/accordion.tsx")
    - get_files("src/lib/utils.ts")
    - get_files("src/app/page.tsx")

    ✅ VALID EXAMPLES:
    - get_files("")                          # project root
    - get_files("src")
    - get_files("src/app")
    - get_files("src/app/components")
    - get_files("src/app/components/ui")

    If your goal is to inspect or modify a specific file:
    1. Call get_files() on the parent directory first
    2. Then use the file-specific tool (e.g. read_file)

    Args:
        directory: Path to a DIRECTORY only (no filenames, no extensions)

    Returns:
        List of file paths contained directly in the given directory.
    """
    repo_manager: RepoManager = config["configurable"]["repo_manager"]
    return repo_manager.get_files_in_directory(directory, True)


@tool()
def search_codebase(query: str, k: int, config: RunnableConfig):
    """
    Search codebase using natural language to find relevant code patterns and implementations.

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
    print("[SEARCH_CODEBASE] tool result: ", result)
    return json.dumps(result)


@tool()
def create_file(file_path: str, content: str, config: RunnableConfig) -> str:
    """Create a new file with specified content. Only use for NEW files that don't exist.
    
    Use this tool to create new components, pages, utilities, or any new code files.
    Always check file_exists() first to avoid errors. Use edit_file() for existing files.

    Args:
    ----
        file_path: Path with extension (e.g. "src/components/UserProfile.tsx", "src/lib/auth.ts")
        content: Complete file content including imports, exports, and proper formatting

    Returns: Success confirmation with linting results

    Example Usage:
    - New component: create_file("src/components/Dashboard.tsx", "import React from 'react'...")
    - New utility: create_file("src/lib/validation.ts", "import { z } from 'zod'...")
    - New page: create_file("src/app/profile/page.tsx", "export default function ProfilePage()...")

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

    print(f"Creating file: {file_path} with content:\n{content}\n\n\n")
    repo_manager.create_file(file_path, content)
    lint_result, lint_logs, _ = repo_manager.lint_file(file_path)

    if not lint_result:
        print(f"Type checking failed for file {file_path}. {lint_logs}")
    return f"Created file<file_path>{file_path}</file_path><eslint_logs>{lint_logs}</eslint_logs>"


@tool()
def edit_file(
    file_path: str,
    config: RunnableConfig,
    content: str,
) -> str:
    """Edit an existing file by replacing its entire content with new content.

    Use this tool to modify existing files. Always read the file first to understand
    the current content, then provide the complete new file content with your changes.

    Args:
    ----
        file_path: Path to existing file (e.g. "src/components/Button.tsx")
        content: Complete new file content including all existing code plus your changes

    Returns: Success confirmation with linting results

    Example Usage:
    1. Read file: read_file("src/components/Button.tsx")
    2. Understand current content and structure
    3. Edit file: edit_file("src/components/Button.tsx", updated_content)

    Best Practices:
    - Always read the file first to understand current content
    - Preserve existing imports, exports, and structure
    - Make minimal, focused changes to achieve the goal
    - Maintain consistent code style and formatting
    - Include proper TypeScript types and error handling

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
    repo_manager.edit_file(file_path, content)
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
def get_project_structure(config: RunnableConfig, depth: int = 5) -> str:
    """Get an overview of the project's directory structure and organization.

    Use this tool at the beginning to understand how the project is organized,
    find key directories, and understand the codebase layout before making changes.

    Args:
    ----
        depth: How deep to explore directories (default: 5 levels)

    Returns: Tree-like structure showing project organization

    Example Usage:
    - Initial exploration: get_project_structure()
    - Deeper dive: get_project_structure(depth=6)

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


FORBIDDEN_FILES = [
    "README.md",
    "package.json",
    "package-lock.json",

]
