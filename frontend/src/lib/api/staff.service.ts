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

export interface KnowledgeDocumentData {
  document_id: string;
  hospital_id: string;
  title: string;
  locale: "en-IN" | "hi-IN" | "gu-IN";
  source_label: string;
  version: number;
  status: "draft" | "approved" | "revoked" | "superseded";
  content_checksum: string;
  effective_from: string | null;
  effective_to: string | null;
  created_at: string;
  approved_at: string | null;
  revoked_at: string | null;
}

export async function listKnowledgeDocuments(
  hospitalId: string,
): Promise<KnowledgeDocumentData[]> {
  return apiFetch<KnowledgeDocumentData[]>("/api/v1/staff/knowledge-documents", {
    hospitalId,
  });
}

export async function approveKnowledgeDocument(
  documentId: string,
  hospitalId: string,
): Promise<KnowledgeDocumentData> {
  return apiFetch<KnowledgeDocumentData>(
    `/api/v1/staff/knowledge-documents/${documentId}/approve`,
    {
      method: "POST",
      hospitalId,
      body: JSON.stringify({}),
    },
  );
}

export async function revokeKnowledgeDocument(
  documentId: string,
  hospitalId: string,
): Promise<KnowledgeDocumentData> {
  return apiFetch<KnowledgeDocumentData>(
    `/api/v1/staff/knowledge-documents/${documentId}/revoke`,
    {
      method: "POST",
      hospitalId,
    },
  );
}

export interface WebsiteImportResponseData {
  source_url: string;
  collected_at: string;
  created_count: number;
  skipped_duplicates: number;
  documents: KnowledgeDocumentData[];
}

export async function importKnowledgeFromWebsite(
  url: string,
  locale: "en-IN" | "hi-IN" | "gu-IN",
  hospitalId: string,
): Promise<WebsiteImportResponseData> {
  return apiFetch<WebsiteImportResponseData>(
    "/api/v1/staff/knowledge-documents/import-website",
    {
      method: "POST",
      hospitalId,
      body: JSON.stringify({ url, locale }),
    },
  );
}
