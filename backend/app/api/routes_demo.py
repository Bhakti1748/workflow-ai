from fastapi import APIRouter, Depends

from ..auth.supabase_auth import AuthenticatedUser, get_current_user
from ..services import supabase_store
from ..ai.gemini_service import is_api_configured, GEMINI_MODEL

router = APIRouter(prefix="/api", tags=["Demo & System"])


@router.post("/demo/seed")
def seed_demo(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    tasks = supabase_store.seed_demo_workspace(user=current_user)
    return {
        "status": "success",
        "message": f"Successfully loaded demo workspace with {len(tasks)} realistic tasks including meeting scenario.",
        "tasks_count": len(tasks),
        "task_count": len(tasks),
    }


@router.get("/health")
def health_check():
    return {
        "status": "healthy",
        "app": "WorkFlow AI",
        "database": "Supabase PostgreSQL",
        "gemini_api_configured": is_api_configured(),
        "model": GEMINI_MODEL,
    }
