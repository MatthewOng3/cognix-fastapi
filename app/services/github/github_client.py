from github import Github
from app.config import settings


# Authentication is defined via github.Auth
from github import Auth

#Use access token for cognix worker repo
token = settings.GITHUB_PAT

if token is None:
    raise ValueError("GITHUB_COGNIX_WORKER_PAT environment variable is not set")
auth = Auth.Token(token)


# Public Web Github
git = Github(auth=auth)

 
