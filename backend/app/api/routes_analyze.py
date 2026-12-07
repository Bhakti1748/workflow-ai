from typing import List
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException

from ..auth.supabase_auth import AuthenticatedUser, get_current_user
from ..schemas.extraction import AnalyzeRequest, ExtractionResult
from ..schemas.work_item import WorkItemResponse
from ..services.file_parser import extract_text_from_file
from ..services import supabase_store
from ..ai.gemini_service import extract_tasks_with_gemini

router = APIRouter(prefix="/api", tags=["Analysis & Ingestion"])


def _infer_source_type(filename: str) -> str:
    lower = (filename or "").lower()
    for ext in ("pdf", "docx", "txt", "md"):
        if lower.endswith(f".{ext}"):
            return ext
    return "text"


@router.post("/analyze", response_model=ExtractionResult)
def analyze_text(
    payload: AnalyzeRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty.")
    try:
        result = extract_tasks_with_gemini(payload.text)
        supabase_store.create_work_item(
            user=current_user,
            source_type="text",
            raw_content=payload.text,
            extraction_result=result,
        )
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI analysis failed: {str(e)}")


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    auto_analyze: bool = Form(True),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        content_bytes = await file.read()
        extracted_text = extract_text_from_file(file.filename, content_bytes)

        if not extracted_text.strip():
            raise HTTPException(
                status_code=400,
                detail="Could not extract readable text from document. Ensure it's not a scanned image PDF.",
            )

        if auto_analyze:
            extraction_result = extract_tasks_with_gemini(extracted_text)
            supabase_store.create_work_item(
                user=current_user,
                source_type=_infer_source_type(file.filename or ""),
                source_filename=file.filename or "",
                raw_content=extracted_text,
                extraction_result=extraction_result,
            )
            return {
                "filename": file.filename,
                "extracted_text": extracted_text,
                "analysis": extraction_result,
            }
        return {
            "filename": file.filename,
            "extracted_text": extracted_text,
        }
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Document upload processing failed: {str(e)}")


@router.get("/work-items", response_model=List[WorkItemResponse])
def list_work_items(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return supabase_store.get_work_items(user=current_user)


@router.get("/work-items/{work_item_id}", response_model=WorkItemResponse)
def get_work_item(
    work_item_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    item = supabase_store.get_work_item_by_id(user=current_user, work_item_id=work_item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Work item not found")
    return item


@router.delete("/work-items/{work_item_id}")
def delete_work_item(
    work_item_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    success = supabase_store.delete_work_item(user=current_user, work_item_id=work_item_id)
    if not success:
        raise HTTPException(status_code=404, detail="Work item not found")
    return {"status": "success", "message": f"Work item {work_item_id} deleted"}
