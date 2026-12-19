// The only module that calls fetch. It resolves API URLs and turns every failure into an
// ApiError carrying the backend's shared error shape (ARCHITECTURE §9.2).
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

/**
 * Calls an /api endpoint and returns its JSON body.
 * Throws ApiError for network failures, non-2xx responses and unreadable bodies.
 */
export async function apiFetch<T>(path: `/api/${string}`, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch (cause) {
    throw new ApiError(0, "network_error", "Cannot reach the API", [], { cause });
  }

  if (!response.ok) {
    throw await errorFromResponse(response);
  }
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
