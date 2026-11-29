/**
 * VoiceCare Centralized API Client
 *
 * Provides a unified, type-safe HTTP client with:
 * - Dynamic base URL resolution (NEXT_PUBLIC_API_BASE_URL, API_BASE_URL, or http://localhost:8000)
 * - Automatic credentials inclusion for session cookies (voicecare_session)
 * - Automatic CSRF token injection from voicecare_csrf cookie for mutating requests
 * - Multi-tenant X-Hospital-ID header management
 * - Normalized, typed ApiError handling with error codes and descriptive messages
 */

import { fetchWithTimeout } from "@/lib/fetch-utils";

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly details?: unknown;

  constructor(status: number, message: string, code: string = "API_ERROR", details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/**
 * Gets the configured backend API base URL.
 * In browser context without NEXT_PUBLIC_API_BASE_URL, returns "" (same-origin)
 * so requests route through the FE-01 /api/v1/[...path] proxy and preserve
 * SameSite=strict session and CSRF cookies.
 */
export function getApiBaseUrl(): string {
  if (typeof process !== "undefined") {
    if (process.env.NEXT_PUBLIC_API_BASE_URL) {
      return process.env.NEXT_PUBLIC_API_BASE_URL.replace(/\/+$/, "");
    }
    if (typeof window === "undefined" && process.env.API_BASE_URL) {
      return process.env.API_BASE_URL.replace(/\/+$/, "");
    }
  }
  return typeof window !== "undefined" ? "" : "http://localhost:8000";
}

/**
 * Reads the CSRF token from browser cookies.
 */
export function readCsrfToken(): string {
  if (typeof document === "undefined") {
    return "";
  }
  const match = document.cookie
    .split("; ")
    .find((row) => row.startsWith("voicecare_csrf="));
  return match ? decodeURIComponent(match.slice("voicecare_csrf=".length)) : "";
}

export interface ApiFetchOptions extends Omit<RequestInit, "headers"> {
  headers?: Record<string, string>;
  hospitalId?: string;
  skipCsrf?: boolean;
  baseUrl?: string;
}

/**
 * Normalized response error extraction for FastAPI HTTPException format.
 */
function extractErrorDetails(payload: unknown, fallbackMessage: string): { code: string; message: string; details?: unknown } {
  if (!payload || typeof payload !== "object") {
    return { code: "UNKNOWN_ERROR", message: fallbackMessage };
  }

  const p = payload as Record<string, unknown>;

  if ("detail" in p) {
    const detail = p.detail;

    // Structured detail: { code: "...", message: "..." }
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const d = detail as Record<string, unknown>;
      const code = typeof d.code === "string" ? d.code : "ERROR";
      const message = typeof d.message === "string" ? d.message : fallbackMessage;
      return { code, message, details: d };
    }

    // Pydantic validation error list: [{ loc: [...], msg: "...", type: "..." }]
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as Record<string, unknown>;
      const field = Array.isArray(first.loc) ? first.loc.slice(1).join(".") : "";
      const msg = typeof first.msg === "string" ? first.msg : "Invalid input";
      return {
        code: "VALIDATION_ERROR",
        message: field ? `${field}: ${msg}` : msg,
        details: detail,
      };
    }

    // String detail
    if (typeof detail === "string") {
      return { code: "ERROR", message: detail };
    }
  }

  if (typeof p.message === "string") {
    return { code: "ERROR", message: p.message };
  }

  return { code: "UNKNOWN_ERROR", message: fallbackMessage };
}

/**
 * Core unified API fetch function.
 */
export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const {
    hospitalId,
    skipCsrf = false,
    baseUrl = getApiBaseUrl(),
    headers = {},
    ...customInit
  } = options;

  const url = path.startsWith("http") ? path : `${baseUrl}${path.startsWith("/") ? "" : "/"}${path}`;
  const method = (customInit.method ?? "GET").toUpperCase();

  const reqHeaders: Record<string, string> = {
    Accept: "application/json",
    ...headers,
  };

  // Include X-Hospital-ID if available
  if (hospitalId) {
    reqHeaders["X-Hospital-ID"] = hospitalId;
  }

  // Include CSRF token for state-changing requests in browser/document environment
  const isStateChanging = ["POST", "PATCH", "PUT", "DELETE"].includes(method);
  if (isStateChanging && !skipCsrf && (typeof window !== "undefined" || typeof document !== "undefined")) {
    const csrf = readCsrfToken();
    if (csrf) {
      reqHeaders["X-CSRF-Token"] = csrf;
    }
  }

  // Set Content-Type: application/json if sending a JSON body string
  if (customInit.body && typeof customInit.body === "string" && !reqHeaders["Content-Type"]) {
    reqHeaders["Content-Type"] = "application/json";
  }

  const response = await fetchWithTimeout(url, {
    credentials: "include",
    ...customInit,
    headers: reqHeaders,
  });

  if (!response.ok) {
    let errorJson: unknown = null;
    try {
      errorJson = await response.json();
    } catch {
      // not JSON
    }

    const { code, message, details } = extractErrorDetails(
      errorJson,
      `API request failed with status ${response.status} (${response.statusText || "Error"})`,
    );

    throw new ApiError(response.status, message, code, details);
  }

  // Handle empty responses (like 204 No Content)
  if (response.status === 204) {
    return {} as T;
  }

  // Check content type before parsing json
  const contentType = response.headers.get("Content-Type") || "";
  if (contentType.includes("application/json")) {
    return (await response.json()) as T;
  }

  return (await response.text()) as unknown as T;
}
