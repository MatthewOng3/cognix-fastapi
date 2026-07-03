"""
TESTING PINECONE FUNCTIONALITY
"""

from fastapi import APIRouter
from app.services.github.github_client import git
from app.services.pinecone.vector import FileMetadata, vec_search_file_metadata, vec_upsert_file_metadata
from app.util.types.api import ApiResponse

router = APIRouter()

test_metadata: list[FileMetadata] = [

    {
        "file_path": "src/pages/LoginPage.tsx",
        "purpose": "Renders the login form for users to authenticate with email and password.",
        "features": ["user-authentication", "login", "form-validation"],
        "keywords": ["login", "auth", "email", "password", "form"]
    },
    {
        "file_path": "src/pages/RegisterPage.tsx",
        "purpose": "Provides a registration form for users to create a new account.",
        "features": ["user-registration", "form-validation", "authentication"],
        "keywords": ["register", "signup", "form", "user", "account"]
    },
    {
        "file_path": "src/pages/SupportPage.tsx",
        "purpose": "Displays a help and support page with contact options and FAQs.",
        "features": ["user-support", "faq", "contact-form"],
        "keywords": ["support", "help", "faq", "contact", "issue"]
    },
    {
        "file_path": "src/components/Navbar.tsx",
        "purpose": "Provides the navigation bar for the app, with links to all main pages.",
        "features": ["navigation", "routing", "user-interface"],
        "keywords": ["navbar", "header", "navigation", "menu", "ui"]
    },
    {
        "file_path": "src/api/auth/login.ts",
        "purpose": "Handles user login requests by validating credentials and returning a token.",
        "features": ["login-api", "authentication", "jwt-token"],
        "keywords": ["login", "auth", "api", "token", "backend"]
    },
    {
        "file_path": "src/api/auth/register.ts",
        "purpose": "Handles new user registration and stores user credentials securely.",
        "features": ["registration-api", "authentication", "database-write"],
        "keywords": ["register", "auth", "api", "user", "backend"]
    },
    {
        "file_path": "src/hooks/useAuth.ts",
        "purpose": "Custom React hook for managing user authentication state across the app.",
        "features": ["auth-state", "react-hooks", "user-session"],
        "keywords": ["auth", "hook", "react", "session", "login"]
    },
    {
        "file_path": "src/utils/validateEmail.ts",
        "purpose": "Provides a utility function to validate email format.",
        "features": ["form-validation", "input-check", "email-verification"],
        "keywords": ["email", "validate", "utils", "regex", "form"]
    },
    {
        "file_path": "src/pages/DashboardPage.tsx",
        "purpose": "Displays user dashboard with personalized data and quick access to features.",
        "features": ["dashboard", "user-data", "quick-navigation"],
        "keywords": ["dashboard", "overview", "user", "data", "ui"]
    },
    {
        "file_path": "src/pages/SettingsPage.tsx",
        "purpose": "Allows users to update personal settings and preferences.",
        "features": ["settings", "user-preferences", "profile-edit"],
        "keywords": ["settings", "profile", "preferences", "edit", "user"]
    }
]


@router.get("/insert-file-metadata", response_model=ApiResponse)
async def insert_file_vector(user_id: str, project_id: str) -> ApiResponse:
    """
     
    """
    try:
        vec_upsert_file_metadata(project_id=project_id, user_id=user_id, metadata_list=test_metadata)

        return ApiResponse(success=True, data=user_id)
    except Exception as e:
        return ApiResponse(success=False, data=None, error=str(e))
 

@router.get("/grab-files", response_model=ApiResponse)
async def search_file_vector(user_id: str, project_id: str) -> ApiResponse:
    """
     
    """
    try:
        res = vec_search_file_metadata(project_id=project_id, user_id=user_id, top_k=5, 
        search_text="I want to add google authentication for the user, I need the login to have google sign in.")

        
        return ApiResponse(success=True, data=res)
    except Exception as e:
        return ApiResponse(success=False, data=None, error=str(e))
    