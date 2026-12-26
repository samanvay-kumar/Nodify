import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, apiSend, type ApiError } from "../../api/client";
import type { AiAccepted, AiSession, AiStatus } from "../../api/types";

const sessionKey = (id: string) => ["ai-sessions", id] as const;

export function useAiStatus() {
  return useQuery<AiStatus, ApiError>({
    queryKey: ["ai-status"],
    queryFn: () => apiFetch("/api/ai/status"),
    staleTime: 60_000,
  });
}

export function useAiSession(id: string | null) {
  return useQuery<AiSession, ApiError>({
    queryKey: sessionKey(id ?? ""),
    queryFn: () => apiFetch(`/api/ai/sessions/${id}`),
    enabled: Boolean(id),
    refetchOnWindowFocus: false,
  });
}

export function useCreateAiSession() {
  const queryClient = useQueryClient();
  return useMutation<AiSession, ApiError, void>({
    mutationFn: () => apiSend("/api/ai/sessions", "POST"),
    onSuccess: (session) => queryClient.setQueryData(sessionKey(session.id), session),
  });
}

export function useSendAiMessage() {
  const queryClient = useQueryClient();
  return useMutation<AiSession, ApiError, { sessionId: string; content: string }>({
    mutationFn: ({ sessionId, content }) =>
      apiSend(`/api/ai/sessions/${sessionId}/messages`, "POST", { content }),
    onSuccess: (session) => queryClient.setQueryData(sessionKey(session.id), session),
    // 409 means another tab stored a turn first: show the stored conversation.
    onError: (error, { sessionId }) => {
      if (error.status === 409) void queryClient.invalidateQueries({ queryKey: sessionKey(sessionId) });
    },
  });
}

export function useAcceptAiProposal() {
  const queryClient = useQueryClient();
  return useMutation<AiAccepted, ApiError, string>({
    mutationFn: (id) => apiSend(`/api/ai/sessions/${id}/accept`, "POST"),
    onSuccess: (_, id) => {
      void queryClient.invalidateQueries({ queryKey: sessionKey(id) });
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
    },
  });
}

export function useDiscardAiSession() {
  const queryClient = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (id) => apiSend(`/api/ai/sessions/${id}`, "DELETE"),
    onSuccess: (_, id) => queryClient.removeQueries({ queryKey: sessionKey(id) }),
  });
}
