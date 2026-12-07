-- WorkFlow AI - Phase 1 Supabase PostgreSQL Schema & Row-Level Security
-- Adapts existing SQLite models (tasks, subtasks, daily_plans) + work_items + profiles

create extension if not exists pgcrypto;

-- Shared updated_at trigger helper with locked search_path
create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- 1. Profiles (1:1 with auth.users)
create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text not null default '',
  full_name text not null default '',
  avatar_url text not null default '',
  default_working_hours double precision not null default 8.0
    constraint profiles_default_working_hours_check check (default_working_hours >= 1.0 and default_working_hours <= 16.0),
  default_start_time text not null default '09:00 AM',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create trigger set_profiles_updated_at
  before update on public.profiles
  for each row
  execute function public.set_updated_at();

alter table public.profiles enable row level security;

create policy "profiles_select_own"
  on public.profiles for select
  to authenticated
  using ((select auth.uid()) = id);

create policy "profiles_insert_own"
  on public.profiles for insert
  to authenticated
  with check ((select auth.uid()) = id);

create policy "profiles_update_own"
  on public.profiles for update
  to authenticated
  using ((select auth.uid()) = id)
  with check ((select auth.uid()) = id);

create policy "profiles_delete_own"
  on public.profiles for delete
  to authenticated
  using ((select auth.uid()) = id);

-- 2. Work Items (unstructured notes, PDFs, DOCX sources + AI extraction summaries)
create table if not exists public.work_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  source_type text not null default 'text'
    constraint work_items_source_type_check check (source_type in ('text', 'pdf', 'docx', 'txt', 'md')),
  source_filename text not null default '',
  raw_content text not null
    constraint work_items_raw_content_not_empty check (length(btrim(raw_content)) > 0),
  summary text not null default '',
  reasoning_summary text not null default '',
  people_detected jsonb not null default '[]'::jsonb
    constraint work_items_people_detected_array check (jsonb_typeof(people_detected) = 'array'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists work_items_user_id_created_at_idx
  on public.work_items (user_id, created_at desc);

create trigger set_work_items_updated_at
  before update on public.work_items
  for each row
  execute function public.set_updated_at();

alter table public.work_items enable row level security;

create policy "work_items_select_own"
  on public.work_items for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "work_items_insert_own"
  on public.work_items for insert
  to authenticated
  with check ((select auth.uid()) = user_id);

create policy "work_items_update_own"
  on public.work_items for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "work_items_delete_own"
  on public.work_items for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- 3. Tasks (adapted from SQLite Task model & CRUD filters)
create table if not exists public.tasks (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  work_item_id uuid references public.work_items(id) on delete set null,
  title text not null
    constraint tasks_title_not_empty check (length(btrim(title)) > 0),
  description text not null default '',
  priority text not null default 'medium'
    constraint tasks_priority_check check (priority in ('high', 'medium', 'low')),
  status text not null default 'todo'
    constraint tasks_status_check check (status in ('todo', 'in_progress', 'completed')),
  deadline text not null default '',
  estimated_minutes integer not null default 30
    constraint tasks_estimated_minutes_check check (estimated_minutes > 0),
  category text not null default 'General',
  assignee text not null default 'Me',
  dependencies jsonb not null default '[]'::jsonb
    constraint tasks_dependencies_array check (jsonb_typeof(dependencies) = 'array'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists tasks_user_id_created_at_idx
  on public.tasks (user_id, created_at desc);

create index if not exists tasks_user_id_status_priority_idx
  on public.tasks (user_id, status, priority);

create index if not exists tasks_work_item_id_idx
  on public.tasks (work_item_id);

create trigger set_tasks_updated_at
  before update on public.tasks
  for each row
  execute function public.set_updated_at();

alter table public.tasks enable row level security;

create policy "tasks_select_own"
  on public.tasks for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "tasks_insert_own"
  on public.tasks for insert
  to authenticated
  with check (
    (select auth.uid()) = user_id
    and (
      work_item_id is null
      or exists (
        select 1 from public.work_items wi
        where wi.id = work_item_id and wi.user_id = (select auth.uid())
      )
    )
  );

create policy "tasks_update_own"
  on public.tasks for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check (
    (select auth.uid()) = user_id
    and (
      work_item_id is null
      or exists (
        select 1 from public.work_items wi
        where wi.id = work_item_id and wi.user_id = (select auth.uid())
      )
    )
  );

create policy "tasks_delete_own"
  on public.tasks for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- 4. Subtasks (normalized from SQLite Task.subtasks_json)
create table if not exists public.subtasks (
  id uuid primary key default gen_random_uuid(),
  task_id uuid not null references public.tasks(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  title text not null
    constraint subtasks_title_not_empty check (length(btrim(title)) > 0),
  completed boolean not null default false,
  position integer not null default 0
    constraint subtasks_position_check check (position >= 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists subtasks_task_id_position_idx
  on public.subtasks (task_id, position);

create index if not exists subtasks_user_id_idx
  on public.subtasks (user_id);

create trigger set_subtasks_updated_at
  before update on public.subtasks
  for each row
  execute function public.set_updated_at();

alter table public.subtasks enable row level security;

create policy "subtasks_select_own"
  on public.subtasks for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "subtasks_insert_own"
  on public.subtasks for insert
  to authenticated
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.tasks t
      where t.id = task_id and t.user_id = (select auth.uid())
    )
  );

create policy "subtasks_update_own"
  on public.subtasks for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check (
    (select auth.uid()) = user_id
    and exists (
      select 1 from public.tasks t
      where t.id = task_id and t.user_id = (select auth.uid())
    )
  );

create policy "subtasks_delete_own"
  on public.subtasks for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- 5. Plans (adapted from SQLite DailyPlan model & DailyPlanResponse)
create table if not exists public.plans (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  plan_date text not null,
  start_time text not null default '09:00 AM',
  working_hours double precision not null default 8.0
    constraint plans_working_hours_check check (working_hours >= 1.0 and working_hours <= 16.0),
  total_planned_minutes integer not null default 0
    constraint plans_total_planned_minutes_check check (total_planned_minutes >= 0),
  summary text not null default '',
  schedule jsonb not null default '[]'::jsonb
    constraint plans_schedule_array check (jsonb_typeof(schedule) = 'array'),
  recommendations jsonb not null default '[]'::jsonb
    constraint plans_recommendations_array check (jsonb_typeof(recommendations) = 'array'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists plans_user_id_created_at_idx
  on public.plans (user_id, created_at desc);

create trigger set_plans_updated_at
  before update on public.plans
  for each row
  execute function public.set_updated_at();

alter table public.plans enable row level security;

create policy "plans_select_own"
  on public.plans for select
  to authenticated
  using ((select auth.uid()) = user_id);

create policy "plans_insert_own"
  on public.plans for insert
  to authenticated
  with check ((select auth.uid()) = user_id);

create policy "plans_update_own"
  on public.plans for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "plans_delete_own"
  on public.plans for delete
  to authenticated
  using ((select auth.uid()) = user_id);
