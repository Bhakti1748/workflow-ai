from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth.supabase_auth import AuthenticatedUser, get_current_user
from ..schemas.task import (
    TaskCreate,
    TaskUpdate,
    TaskResponse,
    BatchApproveRequest,
)
from ..schemas.extraction import BreakdownResponse
from ..services import supabase_store
from ..ai.gemini_service import breakdown_task_with_gemini

router = APIRouter(prefix="/api/tasks", tags=["Tasks"])


@router.get("", response_model=List[TaskResponse])
def list_tasks(
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    assignee: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return supabase_store.get_tasks(
        user=current_user,
        status_filter=status,
        priority=priority,
        category=category,
        assignee=assignee,
        search=search,
    )


@router.post("", response_model=TaskResponse, status_code=201)
def create_task(
    data: TaskCreate,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return supabase_store.create_task(user=current_user, data=data)


@router.post("/batch", response_model=List[TaskResponse], status_code=201)
def batch_create_tasks(
    payload: BatchApproveRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return supabase_store.batch_create_tasks(user=current_user, tasks_data=payload.tasks)


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(
    task_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    task = supabase_store.get_task_by_id(user=current_user, task_id=task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.put("/{task_id}", response_model=TaskResponse)
def update_task(
    task_id: str,
    data: TaskUpdate,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    task = supabase_store.update_task(user=current_user, task_id=task_id, data=data)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.delete("/{task_id}")
def delete_task(
    task_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    success = supabase_store.delete_task(user=current_user, task_id=task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "success", "message": f"Task {task_id} deleted"}


@router.post("/{task_id}/subtasks/{subtask_id}/toggle", response_model=TaskResponse)
def toggle_subtask(
    task_id: str,
    subtask_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    task = supabase_store.toggle_subtask(user=current_user, task_id=task_id, subtask_id=subtask_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task or subtask not found")
    return task


@router.post("/{task_id}/breakdown", response_model=BreakdownResponse)
def breakdown_task(
    task_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    task = supabase_store.get_task_by_id(user=current_user, task_id=task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    subtasks = breakdown_task_with_gemini(task.title, task.description or "")
    return BreakdownResponse(task_id=task.id, suggested_subtasks=subtasks)
