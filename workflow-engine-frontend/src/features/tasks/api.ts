import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, apiSend, apiUpload, type ApiError } from "../../api/client";
import type {
  FileOut,
  NotificationList,
  Notification,
  TaskDecision,
  TaskDecisionResult,
  TaskDetail,
  TaskStatus,
  TaskSummary,
  TaskType,
  TaskTypeCreate,
  TaskTypeUpdate,
} from "../../api/types";

// --- Tasks -------------------------------------------------------------------------------

export function useTasks(mine: boolean, status: TaskStatus | "") {
  const query = new URLSearchParams({ mine: String(mine) });
  if (status) query.set("status", status);
  return useQuery<TaskSummary[], ApiError>({
    queryKey: ["tasks", { mine, status }],
    queryFn: () => apiFetch(`/api/tasks?${query.toString()}`),
  });
}

export function useNeedsReassignment() {
  return useQuery<TaskSummary[], ApiError>({
    queryKey: ["tasks", "needs-reassignment"],
    queryFn: () => apiFetch("/api/tasks/needs-reassignment"),
  });
}

export function useTask(id: string) {
  return useQuery<TaskDetail, ApiError>({
    queryKey: ["tasks", id],
    queryFn: () => apiFetch(`/api/tasks/${id}`),
  });
}

export function useCompleteTask(id: string) {
  const queryClient = useQueryClient();
  return useMutation<TaskDecisionResult, ApiError, TaskDecision>({
    mutationFn: (decision) => apiSend(`/api/tasks/${id}/complete`, "POST", decision),
    onSettled: () =>
      Promise.all(["tasks", "overview", "runs", "workflows"].map((key) => queryClient.invalidateQueries({ queryKey: [key] }))),
  });
}

export function useReassignTask() {
  const queryClient = useQueryClient();
  return useMutation<TaskSummary, ApiError, { taskId: string; assigneeId: string }>({
    mutationFn: ({ taskId, assigneeId }) =>
      apiSend(`/api/tasks/${taskId}/reassign`, "POST", { assignee_id: assigneeId }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["tasks"] }),
  });
}

export function useUploadFile() {
  return useMutation<FileOut, ApiError, File>({
    mutationFn: (file) => apiUpload("/api/files", file),
  });
}

// --- Task types --------------------------------------------------------------------------

export function useTaskTypes() {
  return useQuery<TaskType[], ApiError>({
    queryKey: ["task-types"],
    queryFn: () => apiFetch("/api/task-types"),
  });
}

export function useSaveTaskType() {
  const queryClient = useQueryClient();
  return useMutation<TaskType, ApiError, { id?: string; body: TaskTypeCreate | TaskTypeUpdate }>({
    mutationFn: ({ id, body }) =>
      id ? apiSend(`/api/task-types/${id}`, "PATCH", body) : apiSend("/api/task-types", "POST", body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["task-types"] }),
  });
}

export function useDeleteTaskType() {
  const queryClient = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) => apiSend(`/api/task-types/${id}`, "DELETE"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["task-types"] }),
  });
}

// --- Notifications -----------------------------------------------------------------------

export function useNotifications() {
  return useQuery<NotificationList, ApiError>({
    queryKey: ["notifications"],
    queryFn: () => apiFetch("/api/notifications"),
    refetchInterval: 15_000,
  });
}

export function useMarkNotificationRead() {
  const queryClient = useQueryClient();
  return useMutation<Notification, ApiError, string>({
    mutationFn: (id) => apiSend(`/api/notifications/${id}/read`, "POST"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
  });
}
