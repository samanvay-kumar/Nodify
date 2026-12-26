import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, apiSend, type ApiError } from "../../api/client";
import type { Tenant, TenantCreate, TenantCreated } from "../../api/types";

export function useTenants() {
  return useQuery<Tenant[], ApiError>({
    queryKey: ["tenants"],
    queryFn: () => apiFetch("/api/platform/tenants"),
  });
}

function useTenantMutation<TVars, TResult>(request: (vars: TVars) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation<TResult, ApiError, TVars>({
    mutationFn: request,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["tenants"] }),
  });
}

export const useCreateTenant = () =>
  useTenantMutation((body: TenantCreate) =>
    apiSend<TenantCreated>("/api/platform/tenants", "POST", body),
  );

export const useSetTenantStatus = () =>
  useTenantMutation(({ id, action }: { id: string; action: "suspend" | "activate" }) =>
    apiSend<Tenant>(`/api/platform/tenants/${id}/${action}`, "POST"),
  );

export const useDeleteTenant = () =>
  useTenantMutation((id: string) => apiSend<void>(`/api/platform/tenants/${id}`, "DELETE"));
