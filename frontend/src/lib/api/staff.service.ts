/**
 * Staff Administration & Membership API Service
 */

import { apiFetch } from "./client";

export interface StaffDashboardData {
  user_id: string;
  display_name: string;
  hospital_id: string;
  hospital_name: string;
  role: string;
  permissions: string[];
}

export interface StaffMembershipData {
  membership_id: string;
  hospital_id: string;
  user_id: string;
  display_name: string;
  email: string;
  role: string;
  is_active: boolean;
  account_active: boolean;
}

export interface StaffMembershipCreateData {
  oidc_issuer: string;
  oidc_subject: string;
  email: string;
  display_name: string;
  role: string;
}

export async function getStaffDashboard(hospitalId: string): Promise<StaffDashboardData> {
  return apiFetch<StaffDashboardData>("/api/v1/staff/dashboard", { hospitalId });
}

export async function listStaffMemberships(hospitalId: string): Promise<StaffMembershipData[]> {
  return apiFetch<StaffMembershipData[]>("/api/v1/staff/memberships", { hospitalId });
}

export async function createStaffMembership(
  data: StaffMembershipCreateData,
  hospitalId: string,
): Promise<StaffMembershipData> {
  return apiFetch<StaffMembershipData>("/api/v1/staff/memberships", {
    method: "POST",
    hospitalId,
    body: JSON.stringify(data),
  });
}

export async function updateStaffMembership(
  membershipId: string,
  data: { role?: string; is_active?: boolean },
  hospitalId: string,
): Promise<StaffMembershipData> {
  return apiFetch<StaffMembershipData>(`/api/v1/staff/memberships/${membershipId}`, {
    method: "PATCH",
    hospitalId,
    body: JSON.stringify(data),
  });
}

export async function updateStaffUserStatus(
  userId: string,
  isActive: boolean,
  hospitalId: string,
): Promise<void> {
  return apiFetch<void>(`/api/v1/staff/users/${userId}/status`, {
    method: "PATCH",
    hospitalId,
    body: JSON.stringify({ is_active: isActive }),
  });
}
