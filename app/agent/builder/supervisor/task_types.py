from typing import Annotated, Any, Dict, List, Literal
from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

from app.agent.builder.developer.types import CoderCompletedFile, FileInfo

#==== Base Model Structure for LLM call ====
class BackendContract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    api_endpoint: str = Field(description="API endpoint URL, or empty string if no contract needed")
    request_schema: str | dict = Field(description="Request schema as JSON string or dict, or empty string if no contract needed")
    response_schema: str | dict = Field(description="Response schema as JSON string or dict, or empty string if no contract needed")

class TaskContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    task_context: str = Field(description="Context for the task, or empty string if not needed")
    file_dependencies: List[str] = Field(description="List of file dependencies, or empty array if none")

class SupervisorCoderAgentSubtask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["Backend", "Frontend", "Fullstack"]
    instructions: str 
    instruction_summary: List[str] #Mainly so frontend can display tasks in point format
    context: TaskContext
    contract: BackendContract = Field(description="Backend contract if needed, otherwise use empty strings/dicts")

class SupervisorCoderAgentTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    type: Literal["Backend", "Frontend", "Fullstack"]
    instructions: str
    instruction_summary: List[str]
    context: TaskContext
    subtasks: List[SupervisorCoderAgentSubtask] = Field(description="List of subtasks, or empty array if none")
    contract: BackendContract = Field(description="Backend contract if needed, otherwise use empty strings/dicts")

#==== Model for task input into coder agent ====
class CoderTaskInput(BaseModel):
    parent_instructions: str 
    task_instructions: str
    task_type: Literal['Frontend', 'Backend', 'Fullstack']
    file_dependencies: List[str]
    contract: BackendContract
    task_context: str
    completed_files: List[FileInfo]

#==== Json version of above model so it can be streamed back to Cognix frontend. ====
class BackendContractJson(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    api_endpoint: str | dict = Field(description="API endpoint URL, or empty string if no contract needed")
    request_schema: str  | dict = Field(description="Request schema as JSON string or parsed dict, or empty string if no contract needed")
    response_schema: str | dict = Field(description="Response schema as JSON string or parsed dict, or empty string if no contract needed")

class SupervisorCoderAgentTaskJson(BaseModel):
    model_config = ConfigDict(extra="forbid")
    
    type: Literal["Backend", "Frontend", "Fullstack"]
    instructions: str
    instruction_summary: List[str]
    context: TaskContext
    subtasks: List[SupervisorCoderAgentSubtask] = Field(description="List of subtasks, or empty array if none")
    contract: BackendContractJson