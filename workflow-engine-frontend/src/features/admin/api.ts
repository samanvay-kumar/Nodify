import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, apiSend, type ApiError } from "../../api/client";
import type {
  AuditPage,
  TenantSettings,
  TenantSettingsUpdate,
  User,
  UserCreate,
  UserUpdate,
} from "../../api/types";

// --- Users -------------------------------------------------------------------------------

/** Every user in the organisation; members read it too, for user pickers in task forms. */
export function useUsers() {
  return useQuery<User[], ApiError>({
    queryKey: ["users"],
    queryFn: () => apiFetch("/api/users"),
    staleTime: 60_000,
  });
}

function useUserMutation<TVars>(request: (vars: TVars) => Promise<User>) {
  const queryClient = useQueryClient();
  return useMutation<User, ApiError, TVars>({
    mutationFn: request,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      void queryClient.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
}

export const useCreateUser = () =>
  useUserMutation((body: UserCreate) => apiSend<User>("/api/users", "POST", body));

export const useUpdateUser = () =>
  useUserMutation(({ id, body }: { id: string; body: UserUpdate }) =>
    apiSend<User>(`/api/users/${id}`, "PATCH", body),
  );

export const useDeactivateUser = () =>
  useUserMutation((id: string) => apiSend<User>(`/api/users/${id}/deactivate`, "POST"));

// --- Settings ----------------------------------------------------------------------------

export function useSettings() {
  return useQuery<TenantSettings, ApiError>({
    queryKey: ["settings"],
    queryFn: () => apiFetch("/api/settings"),
  });
}

export function useUpdateSettings() {
  const queryClient = useQueryClient();
  return useMutation<TenantSettings, ApiError, TenantSettingsUpdate>({
    mutationFn: (body) => apiSend("/api/settings", "PATCH", body),
    onSuccess: (settings) => {
      // The rotated secret is shown once; the cache keeps only the masked form.
      queryClient.setQueryData<TenantSettings>(["settings"], { ...settings, signing_secret: null });
    },
  });
}

// --- Audit log ---------------------------------------------------------------------------

export interface AuditFilters {
  entity: string;
  actor_type: string;
  from: string;
  to: string;
}

export function useAuditLogs(filters: AuditFilters, page: number) {
  const query = new URLSearchParams({ page: String(page) });
  if (filters.entity) query.set("entity", filters.entity);
  if (filters.actor_type) query.set("actor_type", filters.actor_type);
  if (filters.from) query.set("from", new Date(filters.from).toISOString());
  if (filters.to) query.set("to", new Date(filters.to).toISOString());
  return useQuery<AuditPage, ApiError>({
    queryKey: ["audit", filters, page],
    queryFn: () => apiFetch(`/api/audit-logs?${query.toString()}`),
    placeholderData: keepPreviousData,
  });
}
