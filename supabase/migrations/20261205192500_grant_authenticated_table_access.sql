-- Ensure authenticated role has table privileges on exposed public tables
-- while keeping anon restricted and Row-Level Security strictly enforced.

grant usage on schema public to authenticated;

grant select, insert, update, delete
  on table public.profiles, public.work_items, public.tasks, public.subtasks, public.plans
  to authenticated;
