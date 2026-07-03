from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
import logfire
from app.api import  builder_agent, product, project_docker, user_project
from app.api.tests import deploy_tests, github_tests, vector_tests
from app.api.webcontainer import snapshot
from app.config import settings

#To get an object back we can use BaseModel from pydantic, easy validation for query parameters
#Adding /docs to the url will give us a nice UI to test the API
print("Running in ENV", settings.ENV)
 
app = FastAPI(
    title="Cognix AI Server",
    description="Server for Cognix AI",
    version="1.0.0",
)
# logfire.instrument_fastapi(app)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],  # NextJS default ports
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global exception handler for validation errors
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    """Handle Pydantic validation errors"""
    errors = []
    for error in exc.errors():
        field = error["loc"][-1] if error["loc"] else "unknown"
        message = error["msg"]
        errors.append(f"{field}: {message}")

    return JSONResponse(
        status_code=400,
        content={
            "success": False,
            "error": "Validation error",
            "details": errors,
        },
    )

@app.exception_handler(ValidationError)
async def pydantic_validation_exception_handler(request, exc):
    """Handle Pydantic model validation errors"""
    errors = []
    for error in exc.errors():
        field = error["loc"][-1] if error["loc"] else "unknown"
        message = error["msg"]
        errors.append(f"{field}: {message}")

    return JSONResponse(
        status_code=400,
        content={
            "success": False,
            "error": "Validation error",
            "details": errors,
        },
    )


app.include_router(product.router, prefix="/api/product", tags=["product-ai"])
app.include_router(builder_agent.router, prefix="/api/builder-agent", tags=["builder-agent"])
app.include_router(github_tests.router, prefix="/api/github_tests", tags=["github-tests"])
app.include_router(vector_tests.router, prefix="/api/vector_tests", tags=["vector-tests"])
app.include_router(user_project.router, prefix="/api/user_project")
app.include_router(deploy_tests.router, prefix="/api/deploy_tests", tags=["deploy-tests"])
app.include_router(project_docker.router)
app.include_router(snapshot.router)

@app.get("/")
def root():
    return {"message": "Hello World", "debug":  "Debug"}

#Path parameter is item id
#app.get("/items/{item_id}", response_model=Item) #response_model is a pydantic model that defines what the response should look like
#def get_items(items: str): #Argument is a query parameter, so ?items=foo
#    return {"items": ["item1", "item2", "item3"]}

