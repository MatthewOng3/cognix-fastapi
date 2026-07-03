import io
import tarfile
import docker
from docker.errors import DockerException
import os
from dotenv import load_dotenv

from app.config import settings 
load_dotenv()

try:
    from docker.client import from_env
    client = from_env()
    
    # Programmatic login
    username = settings.DOCKERHUB_USERNAME
    password = settings.DOCKERHUB_TOKEN 

    if settings.ENV == "production":
        socket_path = "/var/run/docker.sock"
            
        if os.path.exists(socket_path):
            print("🚀 Initializing Docker client for PRODUCTION (socket mounted)")

    print("DOCKER CLIENT", client)
    client.login(username=username, password=password)
    print("✅ Logged in to Docker Hub")
    
except DockerException as e:
    client = None
    print("⚠️ Docker daemon not available. Running in limited mode.", e)

DEFAULT_BASE_IMAGE_NAME = "cognix-base-project-image:latest"
FALLBACK_IMAGE_NAME = "node:22"

def does_image_exist(name: str):
    try:
        client.images.get(name)
        return True
    except Exception:
        return False

def does_image_exist_dockerhub(repository_name: str, tag: str):
    try:
        print(f"Pulling image {repository_name}:{tag} from Docker Hub...")
        
        return client.images.pull(repository=repository_name, tag=tag)
    except Exception as e:
        print(f"Unable to pull image {repository_name}:{tag}: {e}")
        return None

def copy_file_to_container(container_name, src_path, dest_path):
    container = client.containers.get(container_name)

    # Create a tar archive in memory
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        tar.add(src_path, arcname=dest_path.split("/")[-1])
    data.seek(0)

    # Put the archive into the container
    container.put_archive(path="/".join(dest_path.split("/")[:-1]), data=data)

# --- Helper: Run command in container and commit ---
def run_and_commit(image: str, command: str) -> str:
    """Run a command in a container, commit changes, return new image tag."""
    if does_image_exist(image):
        container_image = image
    elif does_image_exist(FALLBACK_IMAGE_NAME):
        container_image = FALLBACK_IMAGE_NAME
    else:
        container_image = DEFAULT_BASE_IMAGE_NAME
    container = client.containers.run(container_image, command, detach=True, tty=True)
    exit_code = container.wait()["StatusCode"]

    if exit_code != 0:
        logs = container.logs().decode()
        container.remove(force=True)
        raise RuntimeError(logs)

    # Commit the container state as new image
    new_image = container.commit(repository=image, tag="latest")
    container.remove(force=True)
    return f"{image}:latest"
