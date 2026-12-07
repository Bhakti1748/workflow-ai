from datetime import datetime, timezone
import json
import uuid
from sqlalchemy import Column, String, Text, DateTime
from ..database.base import Base

class WorkItem(Base):
    __tablename__ = "work_items"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), nullable=False, index=True, default="")
    source_type = Column(String(20), default="text")  # text, pdf, docx, txt, md
    source_filename = Column(String(255), default="")
    raw_content = Column(Text, nullable=False)
    summary = Column(Text, default="")
    reasoning_summary = Column(Text, default="")
    people_detected_json = Column(Text, default="[]")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    @property
    def people_detected(self):
        try:
            return json.loads(self.people_detected_json or "[]")
        except Exception:
            return []

    @people_detected.setter
    def people_detected(self, value):
        self.people_detected_json = json.dumps(value or [])
