from pydantic import BaseModel

class CoderCompletedFile(BaseModel):
    file_purpose: str

class FileInfo(BaseModel):
    path: str
    purpose: str