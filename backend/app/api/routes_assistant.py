from fastapi import APIRouter, Depends

from ..auth.supabase_auth import AuthenticatedUser, get_current_user
from ..schemas.assistant import AssistantRequest, AssistantResponse
from ..services import supabase_store
from ..ai.gemini_service import ask_assistant_with_gemini

router = APIRouter(prefix="/api/assistant", tags=["AI Assistant"])


@router.post("", response_model=AssistantResponse)
@router.post("/chat", response_model=AssistantResponse)
def chat_with_assistant(
    payload: AssistantRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    tasks = supabase_store.get_tasks(user=current_user)
    return ask_assistant_with_gemini(
        query=payload.query,
        tasks=tasks,
        history=payload.history,
    )
