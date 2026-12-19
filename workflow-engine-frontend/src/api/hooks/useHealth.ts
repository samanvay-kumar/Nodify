import { useQuery } from "@tanstack/react-query";

import { ApiError, apiFetch } from "../client";
import type { components } from "../schema";

export type HealthResponse = components["schemas"]["HealthResponse"];

export function useHealth() {
  return useQuery<HealthResponse, ApiError>({
    queryKey: ["health"],
    queryFn: () => apiFetch<HealthResponse>("/api/health"),
    // Report an unreachable API straight away instead of retrying for several seconds.
    retry: false,
  });
}
