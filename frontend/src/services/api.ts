import { Task, TaskCreateInput, TaskUpdateInput, ExtractionResult } from '../types/task';
import { DashboardStats } from '../types/dashboard';
import { DailyPlan } from '../types/planner';
import { AssistantMessage, AssistantResponse } from '../types/assistant';
import { supabase } from '../lib/supabase';

const BASE_URL = import.meta.env.VITE_API_URL || '';

async function getAccessToken(forceRefresh: boolean = false): Promise<string | null> {
  if (forceRefresh) {
    const { data, error } = await supabase.auth.refreshSession();
    if (error) return null;
    return data.session?.access_token ?? null;
  }
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

async function fetchWithAuth(url: string, options: RequestInit = {}): Promise<Response> {
  const token = await getAccessToken(false);
  const headers = new Headers(options.headers);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  let response = await fetch(url, { ...options, headers });

  if (response.status === 401 && token) {
    const refreshedToken = await getAccessToken(true);
    if (refreshedToken) {
      headers.set('Authorization', `Bearer ${refreshedToken}`);
      response = await fetch(url, { ...options, headers });
    }
  }

  return response;
}

async function parseErrorMessage(response: Response, fallback: string): Promise<string> {
  let errorDetail = fallback;
  try {
    const errJson = await response.json();
    errorDetail = errJson.detail || errJson.message || errorDetail;
  } catch {
    const text = await response.text();
    if (text) errorDetail = text;
  }
  if (response.status === 401) {
    return errorDetail || 'Your session expired. Please sign in again.';
  }
  return errorDetail;
}

async function request<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const url = `${BASE_URL}${endpoint}`;
  const headers = new Headers(options?.headers);
  if (!headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetchWithAuth(url, {
    ...options,
    headers,
  });

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'An unexpected error occurred.'));
  }

  return response.json();
}

export const api = {
  // Dashboard
  getDashboard: () => request<DashboardStats>('/api/dashboard'),

  // Tasks
  getTasks: (params?: {
    status?: string;
    priority?: string;
    category?: string;
    assignee?: string;
    search?: string;
  }) => {
    const searchParams = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([key, val]) => {
        if (val && val !== 'all') {
          searchParams.append(key, val);
        }
      });
    }
    const queryStr = searchParams.toString() ? `?${searchParams.toString()}` : '';
    return request<Task[]>(`/api/tasks${queryStr}`);
  },

  getTask: (id: string) => request<Task>(`/api/tasks/${id}`),

  createTask: (data: TaskCreateInput) =>
    request<Task>('/api/tasks', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  updateTask: (id: string, data: TaskUpdateInput) =>
    request<Task>(`/api/tasks/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    }),

  deleteTask: (id: string) =>
    request<{ status: string; message: string }>(`/api/tasks/${id}`, {
      method: 'DELETE',
    }),

  batchCreateTasks: (tasks: TaskCreateInput[]) =>
    request<Task[]>('/api/tasks/batch', {
      method: 'POST',
      body: JSON.stringify({ tasks }),
    }),

  toggleSubtask: (taskId: string, subtaskId: string) =>
    request<Task>(`/api/tasks/${taskId}/subtasks/${subtaskId}/toggle`, {
      method: 'POST',
    }),

  breakdownTask: (taskId: string) =>
    request<{ task_id: string; suggested_subtasks: { title: string; completed: boolean }[] }>(
      `/api/tasks/${taskId}/breakdown`,
      { method: 'POST' }
    ),

  // Analysis & Document Upload
  analyzeText: (text: string) =>
    request<ExtractionResult>('/api/analyze', {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),

  uploadDocument: async (file: File, autoAnalyze: boolean = true) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('auto_analyze', String(autoAnalyze));

    const url = `${BASE_URL}/api/upload`;
    const response = await fetchWithAuth(url, {
      method: 'POST',
      body: formData,
    });

    if (!response.ok) {
      throw new Error(await parseErrorMessage(response, 'Upload failed.'));
    }

    return response.json() as Promise<{
      filename: string;
      extracted_text: string;
      analysis?: ExtractionResult;
    }>;
  },

  // Daily Planner
  createDailyPlan: (workingHours: number = 8.0, startTime: string = '09:00 AM') =>
    request<DailyPlan>('/api/plan', {
      method: 'POST',
      body: JSON.stringify({
        working_hours: workingHours,
        start_time: startTime,
      }),
    }),

  getLatestPlan: () => request<DailyPlan>('/api/plan/latest'),

  // AI Assistant
  askAssistant: (query: string, history: AssistantMessage[] = []) =>
    request<AssistantResponse>('/api/assistant', {
      method: 'POST',
      body: JSON.stringify({
        query,
        history: history.map((h) => ({ role: h.role, content: h.content })),
      }),
    }),

  // Demo & System
  seedDemoWorkspace: () =>
    request<{ status: string; message: string; tasks_count: number }>('/api/demo/seed', {
      method: 'POST',
    }),

  getHealth: () =>
    request<{
      status: string;
      app: string;
      database?: string;
      gemini_api_configured: boolean;
      model: string;
    }>('/api/health'),
};
