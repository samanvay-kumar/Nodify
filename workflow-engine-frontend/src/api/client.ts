// The only module that calls fetch. It resolves API URLs, attaches the session token and turns
// every failure into an ApiError carrying the backend's shared error shape (ARCHITECTURE §9.2).
import type { components } from "./schema";

type ErrorResponse = components["schemas"]["ErrorResponse"];
export type ErrorDetail = components["schemas"]["ErrorDetail"];

const DEFAULT_API_BASE_URL = "http://localhost:8000";

/** Base URL with any trailing slash removed, so paths never produce "//api". */
export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL?.trim() || DEFAULT_API_BASE_URL
).replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: ErrorDetail[];

  constructor(
    status: number,
    code: string,
    message: string,
    details: ErrorDetail[] = [],
    options?: ErrorOptions,
  ) {
    super(message, options);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

// --- Session token -----------------------------------------------------------------------
// Kept in memory and sessionStorage (§9.1): it survives a reload but not a closed tab.

const TOKEN_KEY = "workflow-engine.token";
let accessToken: string | null = sessionStorage.getItem(TOKEN_KEY);
let onUnauthorized: (() => void) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

export function hasAccessToken(): boolean {
  return accessToken !== null;
}

/** Called when a request made with a token gets 401: the session is no longer valid. */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

// --- Requests ----------------------------------------------------------------------------

type ApiPath = `/api/${string}`;

async function request(path: ApiPath, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  const sentToken = accessToken;
  if (sentToken) {
    headers.set("Authorization", `Bearer ${sentToken}`);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch (cause) {
    throw new ApiError(0, "network_error", "Cannot reach the API", [], { cause });
  }

  if (!response.ok) {
    // A failed login also returns 401, but it carries no token and must not end a session.
    if (response.status === 401 && sentToken) {
      onUnauthorized?.();
    }
    throw await errorFromResponse(response);
  }
  return response;
}

/**
 * Calls an /api endpoint and returns its JSON body.
 * Throws ApiError for network failures, non-2xx responses and unreadable bodies.
 */
export async function apiFetch<T>(path: ApiPath, init: RequestInit = {}): Promise<T> {
  const response = await request(path, init);
  if (response.status === 204) {
    return undefined as T;
  }
  try {
    return (await response.json()) as T;
  } catch (cause) {
    const message = "The API returned an unreadable response";
    throw new ApiError(response.status, "invalid_response", message, [], { cause });
  }
}

/** Sends a JSON body (or none) with the given method. */
export function apiSend<T>(path: ApiPath, method: string, body?: unknown): Promise<T> {
  if (body === undefined) {
    return apiFetch<T>(path, { method });
  }
  return apiFetch<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Uploads one file as multipart/form-data; the browser sets the boundary header. */
export function apiUpload<T>(path: ApiPath, file: File, field = "file"): Promise<T> {
  const form = new FormData();
  form.append(field, file);
  return apiFetch<T>(path, { method: "POST", body: form });
}

/** Downloads a protected file and hands it to the browser under its original name. */
export async function apiDownload(path: ApiPath, fallbackName: string): Promise<void> {
  const response = await request(path);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encoded = /filename\*=utf-8''([^;]+)/i.exec(disposition)?.[1];
  const plain = /filename="?([^";]+)"?/i.exec(disposition)?.[1];
  const filename = encoded ? decodeURIComponent(encoded) : (plain ?? fallbackName);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

async function errorFromResponse(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null);
  if (isErrorResponse(body)) {
    const { code, message, details } = body.error;
    return new ApiError(response.status, code, message, details ?? []);
  }
  // Not our error shape, e.g. a proxy error page.
  return new ApiError(response.status, "http_error", response.statusText || `HTTP ${response.status}`);
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  if (typeof body !== "object" || body === null || !("error" in body)) {
    return false;
  }
  const error: unknown = body.error;
  return (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string" &&
    "message" in error &&
    typeof error.message === "string"
  );
}
