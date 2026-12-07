import os
import uuid
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status

from ..auth.supabase_auth import AuthenticatedUser
from ..schemas.extraction import ExtractionResult
from ..schemas.plan import DailyPlanResponse, ScheduleSlot
from ..schemas.task import Subtask, TaskCreate, TaskResponse, TaskUpdate
from ..schemas.work_item import WorkItemResponse


def _is_valid_uuid(value: Optional[str]) -> bool:
    if not value or not isinstance(value, str):
        return False
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def _normalize_uuid(value: Optional[str]) -> Optional[str]:
    if not _is_valid_uuid(value):
        return None
    return str(uuid.UUID(value))


def _get_rest_config() -> tuple[str, str]:
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    publishable_key = (
        os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
        or os.getenv("SUPABASE_ANON_KEY", "").strip()
    )
    if not supabase_url or not publishable_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Supabase database configuration missing. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY.",
        )
    return f"{supabase_url}/rest/v1", publishable_key


def _build_headers(
    user: AuthenticatedUser,
    publishable_key: str,
    prefer: Optional[str] = None,
) -> Dict[str, str]:
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {user.access_token}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _handle_rest_error(response: httpx.Response, context: str) -> None:
    detail = f"Supabase error during {context}."
    try:
        err_json = response.json()
        msg = err_json.get("message") or err_json.get("error_description") or err_json.get("hint")
        if msg:
            detail = f"{detail} {msg}"
    except Exception:
        if response.text:
            detail = f"{detail} {response.text[:200]}"

    if response.status_code == 401:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"},
        )
    if response.status_code == 403:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
    if response.status_code == 400:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail)


def _rest_request(
    method: str,
    user: AuthenticatedUser,
    path: str,
    context: str,
    params: Optional[Dict[str, str]] = None,
    json_body: Any = None,
    prefer: Optional[str] = None,
) -> Any:
    rest_base, publishable_key = _get_rest_config()
    url = f"{rest_base}/{path.lstrip('/')}"
    headers = _build_headers(user, publishable_key, prefer=prefer)

    try:
        with httpx.Client(timeout=15.0) as client:
            response = client.request(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json=json_body,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Unable to connect to Supabase PostgreSQL during {context}: {exc}",
        ) from exc

    if not response.is_success:
        _handle_rest_error(response, context)

    if response.status_code == 204 or not response.text.strip():
        return None
    return response.json()


def _row_to_task_response(row: Dict[str, Any]) -> TaskResponse:
    raw_subtasks = row.get("subtasks") or []
    sorted_subtasks = sorted(
        raw_subtasks,
        key=lambda st: (st.get("position", 0), st.get("created_at") or ""),
    )
    subtasks = [
        Subtask(
            id=str(st["id"]),
            title=st["title"],
            completed=bool(st.get("completed", False)),
        )
        for st in sorted_subtasks
    ]
    return TaskResponse(
        id=str(row["id"]),
        title=row["title"],
        description=row.get("description") or "",
        priority=row.get("priority") or "medium",
        status=row.get("status") or "todo",
        deadline=row.get("deadline") or "",
        estimated_minutes=int(row.get("estimated_minutes") or 30),
        category=row.get("category") or "General",
        assignee=row.get("assignee") or "Me",
        dependencies=list(row.get("dependencies") or []),
        subtasks=subtasks,
        work_item_id=row.get("work_item_id"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _row_to_work_item_response(row: Dict[str, Any]) -> WorkItemResponse:
    return WorkItemResponse(
        id=str(row["id"]),
        source_type=row.get("source_type") or "text",
        source_filename=row.get("source_filename") or "",
        raw_content=row["raw_content"],
        summary=row.get("summary") or "",
        reasoning_summary=row.get("reasoning_summary") or "",
        people_detected=list(row.get("people_detected") or []),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _verify_work_item_ownership(user: AuthenticatedUser, work_item_id: Optional[str]) -> Optional[str]:
    if not work_item_id:
        return None
    normalized = _normalize_uuid(work_item_id)
    if not normalized:
        raise HTTPException(status_code=404, detail="Work item not found")
    item = get_work_item_by_id(user, normalized)
    if not item:
        raise HTTPException(status_code=404, detail="Work item not found")
    return normalized


# -------------------------------------------------------------
# Work Items CRUD
# -------------------------------------------------------------
def create_work_item(
    user: AuthenticatedUser,
    source_type: str,
    raw_content: str,
    extraction_result: ExtractionResult,
    source_filename: str = "",
) -> WorkItemResponse:
    rows = _rest_request(
        "POST",
        user,
        "work_items",
        "create work item",
        json_body={
            "user_id": user.id,
            "source_type": source_type,
            "source_filename": source_filename,
            "raw_content": raw_content,
            "summary": extraction_result.summary or "",
            "reasoning_summary": extraction_result.reasoning_summary or "",
            "people_detected": extraction_result.people_detected or [],
        },
        prefer="return=representation",
    )
    return _row_to_work_item_response(rows[0])


def get_work_items(user: AuthenticatedUser) -> List[WorkItemResponse]:
    rows = _rest_request(
        "GET",
        user,
        "work_items",
        "list work items",
        params={
            "select": "*",
            "user_id": f"eq.{user.id}",
            "order": "created_at.desc",
        },
    )
    return [_row_to_work_item_response(r) for r in (rows or [])]


def get_work_item_by_id(user: AuthenticatedUser, work_item_id: str) -> Optional[WorkItemResponse]:
    normalized = _normalize_uuid(work_item_id)
    if not normalized:
        return None
    rows = _rest_request(
        "GET",
        user,
        "work_items",
        "get work item",
        params={
            "select": "*",
            "id": f"eq.{normalized}",
            "user_id": f"eq.{user.id}",
        },
    )
    if not rows:
        return None
    return _row_to_work_item_response(rows[0])


def delete_work_item(user: AuthenticatedUser, work_item_id: str) -> bool:
    normalized = _normalize_uuid(work_item_id)
    if not normalized:
        return False
    rows = _rest_request(
        "DELETE",
        user,
        "work_items",
        "delete work item",
        params={
            "id": f"eq.{normalized}",
            "user_id": f"eq.{user.id}",
        },
        prefer="return=representation",
    )
    return bool(rows)


# -------------------------------------------------------------
# Tasks & Subtasks CRUD
# -------------------------------------------------------------
def get_tasks(
    user: AuthenticatedUser,
    status_filter: Optional[str] = None,
    priority: Optional[str] = None,
    category: Optional[str] = None,
    assignee: Optional[str] = None,
    search: Optional[str] = None,
) -> List[TaskResponse]:
    params: Dict[str, str] = {
        "select": "*,subtasks(id,title,completed,position,created_at)",
        "user_id": f"eq.{user.id}",
        "order": "created_at.desc",
    }
    if status_filter and status_filter != "all":
        params["status"] = f"eq.{status_filter}"
    if priority and priority != "all":
        params["priority"] = f"eq.{priority}"
    if category and category != "all":
        params["category"] = f"eq.{category}"
    if assignee and assignee != "all":
        params["assignee"] = f"eq.{assignee}"
    if search and search.strip():
        safe_q = search.strip().replace(",", " ").replace("(", " ").replace(")", " ")
        params["or"] = (
            f"(title.ilike.*{safe_q}*,description.ilike.*{safe_q}*,"
            f"category.ilike.*{safe_q}*,assignee.ilike.*{safe_q}*)"
        )

    rows = _rest_request("GET", user, "tasks", "list tasks", params=params)
    return [_row_to_task_response(r) for r in (rows or [])]


def get_task_by_id(user: AuthenticatedUser, task_id: str) -> Optional[TaskResponse]:
    normalized = _normalize_uuid(task_id)
    if not normalized:
        return None
    rows = _rest_request(
        "GET",
        user,
        "tasks",
        "get task",
        params={
            "select": "*,subtasks(id,title,completed,position,created_at)",
            "id": f"eq.{normalized}",
            "user_id": f"eq.{user.id}",
        },
    )
    if not rows:
        return None
    return _row_to_task_response(rows[0])


def _insert_subtasks_for_task(
    user: AuthenticatedUser,
    task_id: str,
    subtasks: List[Subtask],
) -> List[Dict[str, Any]]:
    clean_rows = []
    for idx, st in enumerate(subtasks):
        title = (st.title or "").strip()
        if not title:
            continue
        subtask_id = _normalize_uuid(st.id) or str(uuid.uuid4())
        clean_rows.append({
            "id": subtask_id,
            "task_id": task_id,
            "user_id": user.id,
            "title": title,
            "completed": bool(st.completed),
            "position": idx,
        })
    if not clean_rows:
        return []
    inserted = _rest_request(
        "POST",
        user,
        "subtasks",
        "create subtasks",
        json_body=clean_rows,
        prefer="return=representation",
    )
    return inserted or []


def create_task(
    user: AuthenticatedUser,
    data: TaskCreate,
    explicit_id: Optional[str] = None,
) -> TaskResponse:
    verified_work_item_id = _verify_work_item_ownership(user, data.work_item_id)
    task_id = _normalize_uuid(explicit_id) or str(uuid.uuid4())

    task_payload: Dict[str, Any] = {
        "id": task_id,
        "user_id": user.id,
        "work_item_id": verified_work_item_id,
        "title": data.title.strip(),
        "description": data.description or "",
        "priority": data.priority,
        "status": data.status,
        "deadline": data.deadline or "",
        "estimated_minutes": max(1, int(data.estimated_minutes or 30)),
        "category": data.category or "General",
        "assignee": data.assignee or "Me",
        "dependencies": data.dependencies or [],
    }
    rows = _rest_request(
        "POST",
        user,
        "tasks",
        "create task",
        json_body=task_payload,
        prefer="return=representation",
    )
    created_row = rows[0]
    created_row["subtasks"] = _insert_subtasks_for_task(user, task_id, data.subtasks or [])
    return _row_to_task_response(created_row)


def batch_create_tasks(user: AuthenticatedUser, tasks_data: List[TaskCreate]) -> List[TaskResponse]:
    return [create_task(user, item) for item in tasks_data]


def update_task(user: AuthenticatedUser, task_id: str, data: TaskUpdate) -> Optional[TaskResponse]:
    normalized_task_id = _normalize_uuid(task_id)
    if not normalized_task_id:
        return None

    existing = get_task_by_id(user, normalized_task_id)
    if not existing:
        return None

    patch_body: Dict[str, Any] = {}
    if data.work_item_id is not None:
        patch_body["work_item_id"] = _verify_work_item_ownership(user, data.work_item_id)
    if data.title is not None:
        patch_body["title"] = data.title.strip()
    if data.description is not None:
        patch_body["description"] = data.description
    if data.priority is not None:
        patch_body["priority"] = data.priority
    if data.status is not None:
        patch_body["status"] = data.status
    if data.deadline is not None:
        patch_body["deadline"] = data.deadline
    if data.estimated_minutes is not None:
        patch_body["estimated_minutes"] = max(1, int(data.estimated_minutes))
    if data.category is not None:
        patch_body["category"] = data.category
    if data.assignee is not None:
        patch_body["assignee"] = data.assignee
    if data.dependencies is not None:
        patch_body["dependencies"] = data.dependencies

    if patch_body:
        _rest_request(
            "PATCH",
            user,
            "tasks",
            "update task",
            params={"id": f"eq.{normalized_task_id}", "user_id": f"eq.{user.id}"},
            json_body=patch_body,
            prefer="return=representation",
        )

    if data.subtasks is not None:
        # Replace normalized subtasks for this task cleanly under user ownership
        _rest_request(
            "DELETE",
            user,
            "subtasks",
            "clear subtasks for task update",
            params={"task_id": f"eq.{normalized_task_id}", "user_id": f"eq.{user.id}"},
        )
        _insert_subtasks_for_task(user, normalized_task_id, data.subtasks)

    return get_task_by_id(user, normalized_task_id)


def delete_task(user: AuthenticatedUser, task_id: str) -> bool:
    normalized = _normalize_uuid(task_id)
    if not normalized:
        return False
    rows = _rest_request(
        "DELETE",
        user,
        "tasks",
        "delete task",
        params={"id": f"eq.{normalized}", "user_id": f"eq.{user.id}"},
        prefer="return=representation",
    )
    return bool(rows)


def toggle_subtask(user: AuthenticatedUser, task_id: str, subtask_id: str) -> Optional[TaskResponse]:
    norm_task_id = _normalize_uuid(task_id)
    norm_subtask_id = _normalize_uuid(subtask_id)
    if not norm_task_id or not norm_subtask_id:
        return None

    rows = _rest_request(
        "GET",
        user,
        "subtasks",
        "get subtask",
        params={
            "select": "id,completed",
            "id": f"eq.{norm_subtask_id}",
            "task_id": f"eq.{norm_task_id}",
            "user_id": f"eq.{user.id}",
        },
    )
    if not rows:
        return None

    next_completed = not bool(rows[0].get("completed", False))
    _rest_request(
        "PATCH",
        user,
        "subtasks",
        "toggle subtask",
        params={
            "id": f"eq.{norm_subtask_id}",
            "task_id": f"eq.{norm_task_id}",
            "user_id": f"eq.{user.id}",
        },
        json_body={"completed": next_completed},
    )
    return get_task_by_id(user, norm_task_id)


# -------------------------------------------------------------
# Daily Plans CRUD
# -------------------------------------------------------------
def create_plan(
    user: AuthenticatedUser,
    plan_response: DailyPlanResponse,
    working_hours: float,
    start_time: str,
) -> DailyPlanResponse:
    _rest_request(
        "POST",
        user,
        "plans",
        "create daily plan",
        json_body={
            "user_id": user.id,
            "plan_date": plan_response.date,
            "start_time": start_time,
            "working_hours": float(working_hours),
            "total_planned_minutes": max(0, int(plan_response.total_planned_minutes)),
            "summary": plan_response.summary or "",
            "schedule": [slot.model_dump() for slot in plan_response.schedule],
            "recommendations": plan_response.recommendations or [],
        },
        prefer="return=representation",
    )
    return plan_response


def get_latest_plan(user: AuthenticatedUser) -> Optional[DailyPlanResponse]:
    rows = _rest_request(
        "GET",
        user,
        "plans",
        "get latest daily plan",
        params={
            "select": "*",
            "user_id": f"eq.{user.id}",
            "order": "created_at.desc",
            "limit": "1",
        },
    )
    if not rows:
        return None

    latest = rows[0]
    slots = [ScheduleSlot(**s) for s in (latest.get("schedule") or [])]
    return DailyPlanResponse(
        date=latest["plan_date"],
        working_hours=float(latest.get("working_hours") or 8.0),
        total_planned_minutes=int(latest.get("total_planned_minutes") or 0),
        summary=latest.get("summary") or "",
        schedule=slots,
        recommendations=list(latest.get("recommendations") or []),
    )


# -------------------------------------------------------------
# User-Scoped Demo Seeding
# -------------------------------------------------------------
def seed_demo_workspace(user: AuthenticatedUser) -> List[TaskResponse]:
    """Clears only the current user's Supabase tasks/plans/work_items and seeds demo tasks."""
    _rest_request(
        "DELETE",
        user,
        "tasks",
        "clear user tasks for demo seed",
        params={"user_id": f"eq.{user.id}"},
    )
    _rest_request(
        "DELETE",
        user,
        "plans",
        "clear user plans for demo seed",
        params={"user_id": f"eq.{user.id}"},
    )
    _rest_request(
        "DELETE",
        user,
        "work_items",
        "clear user work_items for demo seed",
        params={"user_id": f"eq.{user.id}"},
    )

    today = date.today()
    tomorrow = today + timedelta(days=1)

    def get_upcoming_weekday(target_weekday_idx: int) -> str:
        days_ahead = (target_weekday_idx - today.weekday()) % 7
        if days_ahead <= 0:
            days_ahead += 7
        return (today + timedelta(days=days_ahead)).isoformat()

    thursday_str = get_upcoming_weekday(3)
    friday_str = get_upcoming_weekday(4)
    monday_str = get_upcoming_weekday(0)
    tomorrow_str = tomorrow.isoformat()
    yesterday_str = (today - timedelta(days=1)).isoformat()

    auth_task_id = str(uuid.uuid4())
    api_test_id = str(uuid.uuid4())
    presentation_id = str(uuid.uuid4())
    submit_id = str(uuid.uuid4())

    demo_specs: List[tuple[Optional[str], TaskCreate]] = [
        (
            auth_task_id,
            TaskCreate(
                title="Implement OAuth & JWT Authentication Flow",
                description="Complete the user authentication module with OAuth2, JWT tokens, session refresh, and role-based access control.",
                priority="high",
                status="in_progress",
                deadline=friday_str,
                estimated_minutes=180,
                category="Backend",
                assignee="Rahul",
                dependencies=[],
                subtasks=[
                    Subtask(title="Configure JWT token generation and validation", completed=True),
                    Subtask(title="Implement OAuth2 Google login callback", completed=True),
                    Subtask(title="Add role-based authorization middleware", completed=False),
                    Subtask(title="Write unit tests for auth endpoints", completed=False),
                ],
            ),
        ),
        (
            presentation_id,
            TaskCreate(
                title="Prepare Hackathon Pitch Deck & Demo Presentation",
                description="Build 10-slide deck covering problem statement, architecture overview, live demo walkthrough, and market potential.",
                priority="high",
                status="in_progress",
                deadline=thursday_str,
                estimated_minutes=120,
                category="Marketing",
                assignee="Priya",
                dependencies=[],
                subtasks=[
                    Subtask(title="Outline value proposition and key metrics", completed=True),
                    Subtask(title="Design Figma slides with UI mockups", completed=False),
                    Subtask(title="Rehearse 3-minute pitch timing", completed=False),
                ],
            ),
        ),
        (
            api_test_id,
            TaskCreate(
                title="Execute End-to-End API Integration Testing",
                description="Verify all REST API endpoints under load, test edge case payloads, validate error responses, and benchmark latency.",
                priority="high",
                status="todo",
                deadline=tomorrow_str,
                estimated_minutes=90,
                category="QA",
                assignee="Me",
                dependencies=[auth_task_id],
                subtasks=[
                    Subtask(title="Write Postman collection for core endpoints", completed=False),
                    Subtask(title="Test boundary conditions & malformed input", completed=False),
                    Subtask(title="Validate response latency < 200ms", completed=False),
                ],
            ),
        ),
        (
            submit_id,
            TaskCreate(
                title="Final Project Packaging & Submission",
                description="Assemble final GitHub repository, write deployment README, record backup demo video, and submit to portal.",
                priority="high",
                status="todo",
                deadline=monday_str,
                estimated_minutes=60,
                category="Management",
                assignee="Me",
                dependencies=[presentation_id, api_test_id],
                subtasks=[
                    Subtask(title="Verify clean git history and remove secrets", completed=False),
                    Subtask(title="Upload video to YouTube unlisted link", completed=False),
                    Subtask(title="Complete devpost/hackathon submission form", completed=False),
                ],
            ),
        ),
        (
            None,
            TaskCreate(
                title="Refine Dashboard UI & Color Hierarchy",
                description="Polish Tailwind CSS spacing, typography, contrast ratios, and responsive layout for mobile screens.",
                priority="medium",
                status="completed",
                deadline=yesterday_str,
                estimated_minutes=75,
                category="Frontend",
                assignee="Me",
                dependencies=[],
                subtasks=[
                    Subtask(title="Audit typography scale & font weights", completed=True),
                    Subtask(title="Implement accessible contrast badges", completed=True),
                ],
            ),
        ),
        (
            None,
            TaskCreate(
                title="Document API Endpoints in OpenAPI & Swagger",
                description="Write comprehensive docstrings, parameter schemas, and response examples for all backend routes.",
                priority="low",
                status="todo",
                deadline=(today + timedelta(days=5)).isoformat(),
                estimated_minutes=45,
                category="Documentation",
                assignee="Rahul",
                dependencies=[],
                subtasks=[
                    Subtask(title="Add summary descriptions to FastAPI decorators", completed=False),
                    Subtask(title="Export openapi.json for frontend codegen", completed=False),
                ],
            ),
        ),
        (
            None,
            TaskCreate(
                title="Setup Automated Database Backup Policy",
                description="Verify daily PostgreSQL backups and point-in-time recovery configuration.",
                priority="low",
                status="completed",
                deadline=yesterday_str,
                estimated_minutes=30,
                category="DevOps",
                assignee="Me",
                dependencies=[],
                subtasks=[
                    Subtask(title="Verify backup schedule", completed=True),
                ],
            ),
        ),
    ]

    created: List[TaskResponse] = []
    for explicit_id, spec in demo_specs:
        created.append(create_task(user, spec, explicit_id=explicit_id))
    return created
