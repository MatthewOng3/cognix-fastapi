import re
from typing import TypedDict

import app.agent.developer.tools.file_system_llm_tools
from app.services.github.github_client import git


class FileReadResult(TypedDict):
    file_path: str
    content: str
    purpose: str | None



def git_repo_get_files_in_directory(repo_id: int, directory = "") -> list[str]:
    """:Description:
        Grab all files within a specific repository from main branch
    :Return:
        Returns a list of file paths in string format for the directory
    """
    repo = git.get_repo(repo_id)
    contents = repo.get_contents(directory)
    #Cast to list, probably bad practice
    if not isinstance(contents, list):
        contents = [contents]
    return [file.path for file in contents]

def git_repo_get_all_files(repo_id: int, path = "") -> list[str]:
    """:Description:
        Grab all files within a specific repository from main branch
    :Return:
        Returns a list of file paths in string format from the entire repo
    """
    #repo = g.get_repo("YOUR_ORG_NAME/project-repo-name")
    repo = git.get_repo(repo_id)

    contents = repo.get_contents(path)
    #Cast to list, probably bad practice
    if not isinstance(contents, list):
        contents = [contents]

    files = []

    while contents:
        file_content = contents.pop(0)
        if file_content.type == "dir":
            sub_contents = repo.get_contents(file_content.path)
            # Ensure sub_contents is always a list
            if isinstance(sub_contents, list):
                contents.extend(sub_contents)
            else:
                contents.append(sub_contents)
        else:
            files.append(file_content.path)
    return files

def git_read_file(repo_id: int, file_path: str) -> FileReadResult:
    """:Description:
        Read all file contents from a specific file path

    :Return:
        content -> File content in string format
        purpose -> Extracted definition within purpose block
    """
    repo = git.get_repo(repo_id)
    file_contents = repo.get_contents(file_path)

    if isinstance(file_contents, list):
        raise ValueError(f"{file_path} is a directory, not a file.")

    content = file_contents.decoded_content.decode("utf-8")

    return {
        "file_path": file_path,
        "content": content,
        "purpose": get_file_purpose(content),
    }

def get_file_purpose(file_content: str) -> str | None:
    """Extracts the <Purpose>...</Purpose> block from the file content.
    Returns the purpose string, or None if not found.
    """
    match = re.search(r"<Purpose>(.*?)</Purpose>", file_content, re.DOTALL)
    if match:
        # Remove leading/trailing whitespace and asterisks (for JS doc comments)
        purpose = match.group(1).strip().lstrip("*").strip()
        return purpose
    return None

def git_create_file(repo_id: int, file_path: str, commit_message: str, content: str) -> bool:
    """:Description:
        Update a file in the repo main branch with new file contents
    :Return:
        True if update succeeded, False otherwise
    """
    try:
        repo = git.get_repo(repo_id)
        app.agent.developer.tools.file_system_llm_tools.create_file(file_path, message=commit_message, content=content, branch="main")
        return True
    except Exception as e:
        print("Error (git_create_file): ",e)
        return False

def git_update_file(repo_id: int, file_path: str, commit_message: str, new_file: str) -> bool:
    """:Description:
        Update a file in the repo main branch with new file contents
    :Return:
        True if update succeeded, False otherwise
    """
    try:
        repo = git.get_repo(repo_id)
        contents = repo.get_contents(file_path, ref="main")

        if isinstance(contents, list):
            raise ValueError(f"{file_path} is a directory, not a file.")

        repo.update_file(file_path, message=commit_message, content=new_file, sha=contents.sha, branch="main")
        return True
    except Exception as e:
        print("Error (git_update_file): ", e)
        return False


def git_delete_file(repo_id: int, file_path: str, commit_message: str):
    """:Description:
        Delete a file in the repo main branch
    :Return:
        True if delete succeeded, False otherwise
    """
    try:
        repo = git.get_repo(repo_id)
        app.agent.developer.tools.file_system_llm_tools.delete_file(file_path, message=commit_message, branch="main")
        return True
    except Exception as e:
        print("Error (git_delete_file): ", e)
        return False

def git_get_clone_url(repo_id: int | str) -> str | None:
    repo = git.get_repo(repo_id)
    return repo.clone_url
