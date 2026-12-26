import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, apiSend, type ApiError } from "../../api/client";
import type {
  DraftSaved,
  Graph,
  ManualRunStarted,
  Overview,
  RunDetail,
  RunPage,
  RunStatus,
  ValidationResult,
  Version,
  WorkflowDetail,
  WorkflowSummary,
} from "../../api/types";

const keys = {
  all: ["workflows"] as const,
  detail: (id: string) => ["workflows", id] as const,
  versions: (id: string) => ["workflows", id, "versions"] as const,
  runs: (id: string, status: RunStatus | "", page: number) =>
    ["workflows", id, "runs", status, page] as const,
  run: (id: string) => ["runs", id] as const,
};

const ACTIVE_RUN: ReadonlySet<RunStatus> = new Set(["queued", "running"]);

// --- Workflows ---------------------------------------------------------------------------

export function useWorkflows() {
  return useQuery<WorkflowSummary[], ApiError>({
    queryKey: keys.all,
    queryFn: () => apiFetch("/api/workflows"),
  });
}

export function useWorkflow(id: string) {
  return useQuery<WorkflowDetail, ApiError>({
    queryKey: keys.detail(id),
    queryFn: () => apiFetch(`/api/workflows/${id}`),
    enabled: Boolean(id),
    // The builder owns the draft while it is open; a background refetch must not replace it.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
}

function useWorkflowMutation<TVars, TResult = WorkflowDetail>(
  request: (vars: TVars) => Promise<TResult>,
) {
  const queryClient = useQueryClient();
  return useMutation<TResult, ApiError, TVars>({
    mutationFn: request,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.all }),
  });
}

export const useCreateWorkflow = () =>
  useWorkflowMutation((name: string) => apiSend<WorkflowDetail>("/api/workflows", "POST", { name }));

export const useRenameWorkflow = () =>
  useWorkflowMutation(({ id, name }: { id: string; name: string }) =>
    apiSend<WorkflowDetail>(`/api/workflows/${id}`, "PATCH", { name }),
  );

export const useDuplicateWorkflow = () =>
  useWorkflowMutation((id: string) => apiSend<WorkflowDetail>(`/api/workflows/${id}/duplicate`, "POST"));

export const useArchiveWorkflow = () =>
  useWorkflowMutation((id: string) => apiSend<WorkflowDetail>(`/api/workflows/${id}/archive`, "POST"));

export const useRestoreWorkflow = () =>
  useWorkflowMutation((id: string) => apiSend<WorkflowDetail>(`/api/workflows/${id}/restore`, "POST"));

export const useDeleteWorkflow = () =>
  useWorkflowMutation((id: string) => apiSend<void>(`/api/workflows/${id}`, "DELETE"));

// --- Drafts, publishing and versions ---------------------------------------------------

export function useSaveDraft(id: string) {
  const queryClient = useQueryClient();
  return useMutation<DraftSaved, ApiError, Graph>({
    mutationFn: (graph) => apiSend(`/api/workflows/${id}/draft`, "PUT", { graph }),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.detail(id), saved.workflow);
      void queryClient.invalidateQueries({ queryKey: keys.all, exact: true });
    },
  });
}

export function useValidateWorkflow(id: string) {
  return useMutation<ValidationResult, ApiError, void>({
    mutationFn: () => apiSend(`/api/workflows/${id}/validate`, "POST"),
  });
}

export function usePublishWorkflow(id: string) {
  const queryClient = useQueryClient();
  return useMutation<Version, ApiError, void>({
    mutationFn: () => apiSend(`/api/workflows/${id}/publish`, "POST"),
    onSuccess: async () => {
      const workflow = await apiFetch<WorkflowDetail>(`/api/workflows/${id}`);
      queryClient.setQueryData(keys.detail(id), workflow);
      await queryClient.invalidateQueries({ queryKey: keys.versions(id) });
      await queryClient.invalidateQueries({ queryKey: keys.all, exact: true });
    },
  });
}

export function useVersions(id: string) {
  return useQuery<Version[], ApiError>({
    queryKey: keys.versions(id),
    queryFn: () => apiFetch(`/api/workflows/${id}/versions`),
    enabled: Boolean(id),
  });
}

export function useRollback(id: string) {
  const queryClient = useQueryClient();
  return useMutation<WorkflowDetail, ApiError, string>({
    mutationFn: (versionId) =>
      apiSend(`/api/workflows/${id}/rollback`, "POST", { version_id: versionId }),
    onSuccess: (workflow) => {
      // Rollback moves the live pointer only; keep the draft that is open in the builder.
      queryClient.setQueryData<WorkflowDetail>(keys.detail(id), (current) =>
        current ? { ...current, live_version_id: workflow.live_version_id, live_version_no: workflow.live_version_no } : workflow,
      );
      void queryClient.invalidateQueries({ queryKey: keys.versions(id) });
      void queryClient.invalidateQueries({ queryKey: keys.all, exact: true });
    },
  });
}

// --- Run history -------------------------------------------------------------------------

export function useRuns(workflowId: string, status: RunStatus | "", page: number) {
  const query = new URLSearchParams({ page: String(page) });
  if (status) query.set("status", status);
  return useQuery<RunPage, ApiError>({
    queryKey: keys.runs(workflowId, status, page),
    queryFn: () => apiFetch(`/api/workflows/${workflowId}/runs?${query.toString()}`),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.items.some((run) => ACTIVE_RUN.has(run.status)) ? 3000 : false,
  });
}

export function useRun(runId: string) {
  return useQuery<RunDetail, ApiError>({
    queryKey: keys.run(runId),
    queryFn: () => apiFetch(`/api/runs/${runId}`),
    refetchInterval: (q) => (q.state.data && ACTIVE_RUN.has(q.state.data.status) ? 2000 : false),
  });
}

/**
 * Runs the live version through the authenticated trigger. The caller supplies the
 * Idempotency-Key, so a retry of one submission reuses it and can never start a second run.
 */
export function useStartRun(workflowId: string) {
  const queryClient = useQueryClient();
  return useMutation<ManualRunStarted, ApiError, { payload: Record<string, unknown>; key: string }>({
    mutationFn: ({ payload, key }) =>
      apiFetch(`/api/workflows/${workflowId}/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": key },
        body: JSON.stringify({ payload }),
      }),
    // Refreshes the run history, the list's latest-run column and the overview.
    onSuccess: () =>
      Promise.all([["workflows"], ["overview"]].map((queryKey) => queryClient.invalidateQueries({ queryKey }))),
  });
}

/** Organisation totals for the admin overview; refreshed while runs are in flight. */
export function useOverview() {
  return useQuery<Overview, ApiError>({
    queryKey: ["overview"],
    queryFn: () => apiFetch("/api/overview"),
    refetchInterval: (q) => (q.state.data && q.state.data.runs.active > 0 ? 5000 : false),
  });
}
