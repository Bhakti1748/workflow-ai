from fastapi import APIRouter, Depends, HTTPException

from ..auth.supabase_auth import AuthenticatedUser, get_current_user
from ..schemas.plan import DailyPlanRequest, DailyPlanResponse
from ..services import supabase_store
from ..ai.gemini_service import generate_daily_plan_with_gemini

router = APIRouter(prefix="/api/plan", tags=["Daily Planner"])


@router.post("", response_model=DailyPlanResponse)
def create_daily_plan(
    payload: DailyPlanRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    tasks = supabase_store.get_tasks(user=current_user)
    plan_response = generate_daily_plan_with_gemini(
        tasks=tasks,
        working_hours=payload.working_hours,
        start_time=payload.start_time,
    )
    return supabase_store.create_plan(
        user=current_user,
        plan_response=plan_response,
        working_hours=payload.working_hours,
        start_time=payload.start_time,
    )


@router.get("/latest", response_model=DailyPlanResponse)
def get_latest_plan(
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    latest = supabase_store.get_latest_plan(user=current_user)
    if not latest:
        raise HTTPException(status_code=404, detail="No daily plan generated yet.")
    return latest
