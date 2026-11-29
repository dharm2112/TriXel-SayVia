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
 * Authenticates staff with email and password.
 * Automatically sets the session cookie and CSRF cookie on the browser.
 */
export async function login(
  email: string,
  password: string,
): Promise<StaffIdentityResponse> {
  return apiFetch<StaffIdentityResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
    skipCsrf: true,
  });
}

/**
 * Updates the current staff member's password and invalidates other sessions.
 */
export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<{ status: string }> {
  return apiFetch<{ status: string }>("/api/v1/auth/password/change", {
    method: "POST",
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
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
