import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { useNavigate } from "react-router";

import { apiFetch, apiSend, hasAccessToken, setAccessToken, type ApiError } from "../../api/client";
import type { LoginRequest, LoginResponse, Principal, TenantUser } from "../../api/types";

export const SESSION_KEY = ["session"] as const;

export function isTenantUser(principal: Principal | undefined): principal is TenantUser {
  return principal?.kind === "tenant_user";
}

/** The signed-in principal, restored from the stored token after a reload (§9.1). */
export function useSession() {
  return useQuery<Principal, ApiError>({
    queryKey: SESSION_KEY,
    queryFn: () => apiFetch<Principal>("/api/auth/me"),
    enabled: hasAccessToken(),
    staleTime: Infinity,
    retry: false,
  });
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation<LoginResponse, ApiError, LoginRequest>({
    mutationFn: (body) => apiSend<LoginResponse>("/api/auth/login", "POST", body),
    onSuccess: (response) => {
      // Cached data belongs to the previous principal and possibly another tenant.
      queryClient.clear();
      setAccessToken(response.access_token);
      queryClient.setQueryData(SESSION_KEY, response.user);
    },
  });
}

export function useLogout() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return useCallback(() => {
    setAccessToken(null);
    queryClient.clear();
    void navigate("/login", { replace: true });
  }, [queryClient, navigate]);
}

/** The signed-in tenant user. Only for pages behind the tenant guard in the app shell. */
export function useTenantUser(): TenantUser {
  const { data } = useSession();
  if (!isTenantUser(data)) {
    throw new Error("This page is for organisation users");
  }
  return data;
}
