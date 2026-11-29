/**
 * Staff Authentication API Service
 */

import { apiFetch } from "./client";

export interface MembershipSummary {
  membership_id: string;
  hospital_id: string;
  hospital_name: string;
  role: string;
  is_active: boolean;
}

export interface StaffIdentityResponse {
  user_id: string;
  display_name: string;
  email: string;
  memberships: MembershipSummary[];
}

/**
 * Retrieves the currently authenticated staff identity and active hospital memberships.
 */
export async function getMe(): Promise<StaffIdentityResponse> {
  return apiFetch<StaffIdentityResponse>("/api/v1/auth/me");
}

/**
 * Initiates development login (available when APP_ENV=development and AUTH_MODE=development).
 * Automatically sets the session cookie and CSRF cookie on the browser.
 */
export async function devLogin(): Promise<StaffIdentityResponse> {
  return apiFetch<StaffIdentityResponse>("/api/v1/auth/dev-login", {
    method: "POST",
    skipCsrf: true, // Login endpoint initiates CSRF token creation
  });
}

/**
 * Logs out of the active staff session and revokes the session on the backend.
 */
export async function logout(): Promise<void> {
  return apiFetch<void>("/api/v1/auth/logout", {
    method: "POST",
  });
}

/**
 * Returns the URL to initiate OIDC authorization redirect.
 */
export function getOidcLoginUrl(apiBaseUrl?: string): string {
  const base = apiBaseUrl || "";
  return `${base}/api/v1/auth/oidc/login`;
}
