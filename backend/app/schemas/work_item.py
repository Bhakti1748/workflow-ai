from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel

class WorkItemResponse(BaseModel):
    id: str
    source_type: str
    source_filename: str = ""
    raw_content: str
    summary: str = ""
    reasoning_summary: str = ""
    people_detected: List[str] = []
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True
