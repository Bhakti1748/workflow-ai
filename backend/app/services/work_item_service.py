import uuid
from typing import List, Optional
from sqlalchemy.orm import Session
from ..models.work_item import WorkItem
from ..schemas.extraction import ExtractionResult


def create_work_item(
    db: Session,
    user_id: str,
    source_type: str,
    raw_content: str,
    extraction_result: ExtractionResult,
    source_filename: str = "",
) -> WorkItem:
    item = WorkItem(
        id=str(uuid.uuid4()),
        user_id=user_id,
        source_type=source_type,
        source_filename=source_filename,
        raw_content=raw_content,
        summary=extraction_result.summary or "",
        reasoning_summary=extraction_result.reasoning_summary or "",
    )
    item.people_detected = extraction_result.people_detected or []
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def get_work_items(db: Session, user_id: str) -> List[WorkItem]:
    return (
        db.query(WorkItem)
        .filter(WorkItem.user_id == user_id)
        .order_by(WorkItem.created_at.desc())
        .all()
    )


def get_work_item_by_id(db: Session, work_item_id: str, user_id: str) -> Optional[WorkItem]:
    return (
        db.query(WorkItem)
        .filter(WorkItem.id == work_item_id, WorkItem.user_id == user_id)
        .first()
    )


def delete_work_item(db: Session, work_item_id: str, user_id: str) -> bool:
    item = get_work_item_by_id(db, work_item_id, user_id)
    if not item:
        return False
    db.delete(item)
    db.commit()
    return True
