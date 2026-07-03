from __future__ import annotations

import asyncio
import json
import os
import requests
import subprocess
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.services.github.repo_manager import RepoManager
from app.util.logger import AppLogger

logger = AppLogger("app/agent/developer/tools")


class InstallDependenciesInput(BaseModel):
    dependencies: list[str] = Field(
        default_factory=list,
        description="Runtime deps (e.g. ['react@18', 'next']).",
    )
    dev_dependencies: list[str] = Field(
        default_factory=list,
        description="Dev deps (e.g. ['typescript', 'eslint']).",
    )
    manager: str = Field(
        default="npm",
        description="Package manager: 'npm' or 'pnpm'. Defaults to npm.",
    )


def _sanitize_deps(deps: list[str]) -> list[str]:
    """Ensure deps are valid strings."""
    return [d.strip() for d in deps if d.strip()]

def get_latest_version(package_name: str) -> str:
    """Fetch the latest version of a package from npm registry API.
    
    Works cross-platform without requiring npm to be installed.
    """
    try:
        # Remove any existing version specifier for the lookup
        clean_name = package_name.split("@")[0] if not package_name.startswith("@") else package_name
        
        # Query npm registry API directly
        url = f"https://registry.npmjs.org/{clean_name}/latest"
        logger.info(
            func_name="get_latest_version",
            msg=f"Fetching version from npm registry: {url}"
        )
        
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        version = data.get("version")
        
        if not version:
            raise Exception(f"No version found for package '{clean_name}'")
        
        logger.info(
            func_name="get_latest_version",
            msg=f"Found version for {clean_name}: {version}"
        )
        
        return f"^{version}"  # Use caret range for compatible updates
        
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 404:
            logger.error(
                func_name="get_latest_version",
                msg=f"Package '{clean_name}' not found in npm registry"
            )
            raise Exception(f"Package '{clean_name}' not found in npm registry")
        logger.error(
            func_name="get_latest_version",
            msg=f"HTTP error fetching '{clean_name}': {e}"
        )
        raise Exception(f"HTTP error fetching version for '{clean_name}': {e}")
    except requests.exceptions.Timeout:
        logger.error(
            func_name="get_latest_version",
            msg=f"Timeout while fetching version for '{clean_name}'"
        )
        raise Exception(f"Timeout while fetching version for '{clean_name}'. Check your network connection.")
    except requests.exceptions.RequestException as e:
        logger.error(
            func_name="get_latest_version",
            msg=f"Network error fetching '{clean_name}': {e}"
        )
        raise Exception(f"Network error fetching version for '{clean_name}': {e}")
    except Exception as e:
        logger.error(
            func_name="get_latest_version",
            msg=f"Error fetching version for {package_name}: {e}"
        )
        raise

@tool("install_dependencies", args_schema=InstallDependenciesInput)
async def install_dependencies(config: RunnableConfig,
                         dependencies: list[str],
    dev_dependencies: list[str],
    manager: str = "npm") -> dict[str, Any]:
    """
    Install npm packages required for implementing features.
    This is an expensive operation, so install ALL needed packages in a single call.
    Install npm packages by updating package.json and rebuilding the Docker image.
    
    This ensures clean, reproducible builds without mount conflicts.
    
    Args:
    ----
        dependencies: Runtime packages (e.g. ["@tanstack/react-query@5.0.0", "zod"])
        dev_dependencies: Development packages (e.g. ["@types/node", "eslint-config-custom"])
        manager: Package manager (default: "npm")

    Returns: Installation results with success status and logs

    Example Usage:
    - UI packages: install_dependencies(["@radix-ui/react-dialog", "lucide-react"], [])
    - Dev tools: install_dependencies([], ["@types/react", "eslint-plugin-custom"])
    - Mixed: install_dependencies(["zod", "react-hook-form"], ["@types/node"])

    Best Practices:
    - Specify exact versions when known (package@version)
    - Use latest version if unsure (package without @version)
    - Group related packages in single installation
    - Check existing packages first with check_dependencies()

    """
    # if len(dependencies) + len(dev_dependencies) == 0:
    #     return {
    #         "success": False,
    #         "stderr": "Error: Both dependencies and dev_dependencies are empty",
    #     }

    # try:
    #     repo_manager: RepoManager = config["configurable"]["repo_manager"]
    #     project_id = config["configurable"]["project_id"]
        
    #     deps = _sanitize_deps(dependencies or [])
    #     devs = _sanitize_deps(dev_dependencies or [])
        
    #     logger.info(
    #         func_name="install_dependencies",
    #         msg=f"Installing {len(deps)} runtime and {len(devs)} dev dependencies"
    #     )
        
    #     # Read current package.json
    #     package_json_path = os.path.join(repo_manager.local_path, "package.json")
    #     logger.info(
    #         func_name="install_dependencies",
    #         msg=f"Reading package.json from: {package_json_path}"
    #     )
        
    #     with open(package_json_path, 'r') as f:
    #         package_data = json.load(f)
        
    #     # Log current state
    #     current_deps = package_data.get("dependencies", {})
    #     current_dev_deps = package_data.get("devDependencies", {})
    #     logger.info(
    #         func_name="install_dependencies",
    #         msg=f"Current dependencies: {len(current_deps)} runtime, {len(current_dev_deps)} dev"
    #     )
        
    #     # Update dependencies
    #     installed = []
        
    #     if deps:
    #         if "dependencies" not in package_data:
    #             package_data["dependencies"] = {}
            
    #         for dep in deps:
    #             # Parse package name and version
    #             if "@" in dep and not dep.startswith("@"):
    #                 # Regular package with version: "axios@1.6.0"
    #                 pkg_name, version = dep.rsplit("@", 1)
    #             elif dep.startswith("@") and dep.count("@") > 1:
    #                 # Scoped package with version: "@radix-ui/react-dialog@1.0.0"
    #                 pkg_name, version = dep.rsplit("@", 1)
    #             else:
    #                 # No version specified - fetch latest
    #                 pkg_name = dep
    #                 logger.info(
    #                     func_name="install_dependencies",
    #                     msg=f"Fetching latest version for {pkg_name}..."
    #                 )
    #                 version = get_latest_version(pkg_name)
                
    #             package_data["dependencies"][pkg_name] = version
    #             installed.append(f"{pkg_name}@{version}")
                
    #             logger.info(
    #                 func_name="install_dependencies",
    #                 msg=f"Adding runtime dependency: {pkg_name}@{version}"
    #             )
        
    #     if devs:
    #         if "devDependencies" not in package_data:
    #             package_data["devDependencies"] = {}
            
    #         for dev in devs:
    #             # Parse package name and version
    #             if "@" in dev and not dev.startswith("@"):
    #                 pkg_name, version = dev.rsplit("@", 1)
    #             elif dev.startswith("@") and dev.count("@") > 1:
    #                 pkg_name, version = dev.rsplit("@", 1)
    #             else:
    #                 pkg_name = dev
    #                 logger.info(
    #                     func_name="install_dependencies",
    #                     msg=f"Fetching latest version for {pkg_name}..."
    #                 )
    #                 version = get_latest_version(pkg_name)
                
    #             package_data["devDependencies"][pkg_name] = version
    #             installed.append(f"{pkg_name}@{version}")
                
    #             logger.info(
    #                 func_name="install_dependencies",
    #                 msg=f"Adding dev dependency: {pkg_name}@{version}"
    #             )
        
    #     # Write updated package.json
    #     logger.info(
    #         func_name="install_dependencies",
    #         msg="Writing updated package.json"
    #     )
        
    #     with open(package_json_path, 'w') as f:
    #         json.dump(package_data, f, indent=2)
        
    #     # Log final state
    #     new_deps = package_data.get("dependencies", {})
    #     new_dev_deps = package_data.get("devDependencies", {})
    #     logger.info(
    #         func_name="install_dependencies",
    #         msg=f"✅ Updated package.json - Total: {len(new_deps)} runtime, {len(new_dev_deps)} dev dependencies"
    #     )
        
    #     # Pretty print the changes
    #     print("\n" + "="*60)
    #     print("PACKAGE.JSON UPDATED")
    #     print("="*60)
        
    #     if deps:
    #         print(f"\n📦 Runtime Dependencies Added ({len(deps)}):")
    #         for dep in installed:
    #             if any(d.split('@')[0] in dep for d in deps):
    #                 print(f"  + {dep}")
        
    #     if devs:
    #         print(f"\n🔧 Dev Dependencies Added ({len(devs)}):")
    #         for dev in installed:
    #             if any(d.split('@')[0] in dev for d in devs):
    #                 print(f"  + {dev}")
        
    #     print(f"\n💡 Total packages: {len(new_deps)} runtime, {len(new_dev_deps)} dev")
        
    #     # Pretty print dependency sections
    #     print("\n" + "="*60)
    #     print("ALL DEPENDENCIES IN PACKAGE.JSON")
    #     print("="*60)
        
    #     if new_deps:
    #         print(f"\n📦 dependencies ({len(new_deps)}):")
    #         for pkg, version in sorted(new_deps.items()):
    #             print(f"  {pkg}: {version}")
        
    #     if new_dev_deps:
    #         print(f"\n🔧 devDependencies ({len(new_dev_deps)}):")
    #         for pkg, version in sorted(new_dev_deps.items()):
    #             print(f"  {pkg}: {version}")
        
    #     print("="*60 + "\n")
        
    #     output = {
    #         "success": True,
    #         "message": f"✅ Updated package.json with {len(installed)} packages. Dependencies will be installed during next build.",
    #         "packages_added": installed,
    #         "total_dependencies": len(new_deps),
    #         "total_dev_dependencies": len(new_dev_deps),
    #     }
        
    #     logger.info(
    #         func_name="install_dependencies",
    #         msg=f"Installation complete: {installed}"
    #     )
    #     return output
        
    # except FileNotFoundError as e:
    #     logger.error(
    #         func_name="install_dependencies",
    #         msg=f"package.json not found: {e}"
    #     )
    #     return {
    #         "success": False,
    #         "stderr": f"package.json not found: {str(e)}",
    #     }
    # except json.JSONDecodeError as e:
    #     logger.error(
    #         func_name="install_dependencies",
    #         msg=f"Invalid package.json format: {e}"
    #     )
    #     return {
    #         "success": False,
    #         "stderr": f"Invalid package.json format: {str(e)}",
    #     }
    # except Exception as e:
    #     logger.error(
    #         func_name="install_dependencies",
    #         msg=f"Error installing dependencies: {e}"
    #     )
    #     return {
    #         "success": False,
    #         "stderr": str(e),
    #     }
    if len(dependencies) + len(dev_dependencies) == 0:
        return {"success": False, "stderr": "Error: Both dependencies and dev_dependencies are empty"}

    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        deps = _sanitize_deps(dependencies or [])
        devs = _sanitize_deps(dev_dependencies or [])

        manager = "npm"
        install_cmds = []
        package_json_path = os.path.join(repo_manager.local_path, "package.json")
        
        if deps:
            install_cmds.append(["npm", "install", "--save"] + deps)
        if devs:
            install_cmds.append(["npm", "install", "--save-dev"] + devs)

        output = {}
        
        for cmd in install_cmds:
            install_cmd = " ".join(cmd)
            
            # ✅ Run sync function in thread pool - doesn't block event loop
            base_image = await asyncio.to_thread(
                repo_manager.get_dev_image
            )
            
            volumes = {
                package_json_path: {"bind": "/app/package.json", "mode": "rw"},
            }
            
            # ✅ Run sync function in thread pool - doesn't block event loop
            result, logs, container = await asyncio.to_thread(
                repo_manager.run_docker_command,
                command=install_cmd,
                image=base_image,
                commit_image=False,
                build_args={},
                volumes=volumes
            )

            # Commit container
            if result and container:
                repo, tag = base_image.split(":")
                logger.info(func_name="install_dependencies", msg=f"Committing container as {repo}:{tag}")
                
                # ✅ Run in thread pool
                await asyncio.to_thread(container.commit, repository=repo, tag=tag)
                
                logger.info(func_name="install_dependencies", msg=f"✓ Committed to {repo}:{tag}")
                
                # ✅ Run in thread pool
                await asyncio.to_thread(container.remove, force=True)

            if "--save-dev" in install_cmd or "-D" in install_cmd:
                package_type = "dev_dependencies"
            else:
                package_type = "runtime_dependencies"
            output[package_type] = {"success": result, "logs": logs}
            
        logger.info(func_name="install_dependencies", msg=f"Installed Dependencies: {output}")
        return output
        
    except Exception as e:
        print("Error (install_dependencies):", e)
        return {"success": False, "stderr": str(e)}


@tool("install_dependencies", args_schema=InstallDependenciesInput)
async def install_dependencies_dokku(
    config: RunnableConfig,
    dependencies: list[str],
    dev_dependencies: list[str],
    manager: str = "npm",
) -> dict[str, Any]:
    """
    Install npm packages directly on the running Dokku preview container.
    This is an expensive operation, so install ALL needed packages in a single call.

    Args:
    ----
        dependencies: Runtime packages (e.g. ["@tanstack/react-query@5.0.0", "zod"])
        dev_dependencies: Development packages (e.g. ["@types/node", "eslint-config-custom"])
        manager: Package manager (default: "npm")

    Returns: Installation results with success status and logs

    Example Usage:
    - UI packages: install_dependencies_dokku(["@radix-ui/react-dialog", "lucide-react"], [])
    - Dev tools: install_dependencies_dokku([], ["@types/react", "eslint-plugin-custom"])
    - Mixed: install_dependencies_dokku(["zod", "react-hook-form"], ["@types/node"])

    Best Practices:
    - Specify exact versions when known (package@version)
    - Use latest version if unsure (package without @version)
    - Group related packages in single installation
    """
    if len(dependencies) + len(dev_dependencies) == 0:
        return {"success": False, "stderr": "Both dependencies and dev_dependencies are empty"}

    try:
        repo_manager: RepoManager = config["configurable"]["repo_manager"]
        dokku = repo_manager.dokku_client
        deps = _sanitize_deps(dependencies or [])
        devs = _sanitize_deps(dev_dependencies or [])

        logger.info(
            func_name="install_dependencies_dokku",
            msg=f"Installing {len(deps)} runtime and {len(devs)} dev deps on Dokku container",
        )

        output = {}

        # Install runtime dependencies via dokku enter
        if deps:
            logger.info(func_name="install_dependencies_dokku", msg=f"npm install --save {' '.join(deps)}")
            success, logs = await asyncio.to_thread(
                dokku.run_npm_command, f"install --save {' '.join(deps)}"
            )
            output["runtime_dependencies"] = {"success": success, "logs": logs}

        # Install dev dependencies via dokku enter
        if devs:
            logger.info(func_name="install_dependencies_dokku", msg=f"npm install --save-dev {' '.join(devs)}")
            success, logs = await asyncio.to_thread(
                dokku.run_npm_command, f"install --save-dev {' '.join(devs)}"
            )
            output["dev_dependencies"] = {"success": success, "logs": logs}

        # Pull updated package.json back to local repo so future rsync won't overwrite it
        pkg_success, pkg_content = await asyncio.to_thread(
            dokku.execute_command, "cat /app/package.json", 30, True
        )
        if pkg_success and pkg_content:
            # SSH PTYs convert \n to \r\n; strip carriage returns to keep Unix line endings
            pkg_content = pkg_content.replace("\r\n", "\n").replace("\r", "")
            package_json_path = os.path.join(repo_manager.local_path, "package.json")
            with open(package_json_path, "w") as f:
                f.write(pkg_content)
            logger.info(
                func_name="install_dependencies_dokku",
                msg="Synced updated package.json back to local repo",
            )

        logger.info(func_name="install_dependencies_dokku", msg=f"Result: {output}")
        return output

    except Exception as e:
        logger.error(func_name="install_dependencies_dokku", msg=f"Error: {e}")
        return {"success": False, "stderr": str(e)}


@tool()
def e2e_test(_: RunnableConfig):
    """Run E2E tests"""
    return "Does nothing."


@tool()
def ask_secrets(secret_name: str, _: RunnableConfig) -> str:
    """Get the value of a secret"""
    return secret_name
