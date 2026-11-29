/**
 * FE-05: Tests for Staff Portal RBAC, real Knowledge API integration,
 * same-origin browser API client, and prototype-only notices.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  StaffWorkspaceContext,
  type StaffWorkspaceContextValue,
} from "@/app/staff/staff-workspace";
import { StaffKnowledgeView } from "@/components/staff/staff-knowledge-view";
import { StaffMembershipsView } from "@/components/staff/staff-memberships-view";
import { StaffQueueView } from "@/components/staff/staff-queue-view";
import { StaffSettingsView } from "@/components/staff/staff-settings-view";
import { getApiBaseUrl } from "@/lib/api/client";
import {
  approveKnowledgeDocument,
  listKnowledgeDocuments,
  revokeKnowledgeDocument,
} from "@/lib/api/staff.service";

function makeWorkspace(permissions: string[]): StaffWorkspaceContextValue {
  return {
    apiBaseUrl: "",
    identity: {
      user_id: "user-1",
      display_name: "Test Staff",
      email: "staff@voicecare.example",
      memberships: [
        {
          membership_id: "m-1",
          hospital_id: "hosp-1",
          hospital_name: "Main Hospital",
          role: "receptionist",
          is_active: true,
        },
      ],
    },
    dashboard: {
      hospital_id: "hosp-1",
      hospital_name: "Main Hospital",
      role: "receptionist",
      permissions,
    },
    hospitalId: "hosp-1",
    hospitalName: "Main Hospital",
    loading: false,
    error: "",
    setHospitalId: vi.fn(),
    request: vi.fn(),
    hasPermission: (perm: string) => permissions.includes(perm),
    setError: vi.fn(),
    loginWithPassword: vi.fn(),
    logoutUser: vi.fn(),
    refresh: vi.fn(),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("FE-05: Browser same-origin client & knowledge API service", () => {
  it("returns empty string (same-origin) in browser when NEXT_PUBLIC_API_BASE_URL is unset", () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "");
    vi.stubGlobal("window", {});
    expect(getApiBaseUrl()).toBe("");
  });

  it("calls knowledge-documents endpoints with X-Hospital-ID and X-CSRF-Token", async () => {
    vi.stubGlobal("window", {});
    vi.stubGlobal("document", { cookie: "voicecare_csrf=csrf-tok-1" });
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "");

    const doc = {
      document_id: "doc-1",
      hospital_id: "hosp-1",
      title: "OPD Hours",
      locale: "en-IN",
      source_label: "Policy v1",
      version: 1,
      status: "approved",
      content_checksum: "abc",
      effective_from: null,
      effective_to: null,
      created_at: "2026-11-29T00:00:00Z",
      approved_at: "2026-11-29T00:00:00Z",
      revoked_at: null,
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify([doc]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(doc), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ...doc, status: "revoked" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    const listed = await listKnowledgeDocuments("hosp-1");
    expect(listed).toHaveLength(1);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/v1/staff/knowledge-documents",
      expect.objectContaining({
        credentials: "include",
        headers: expect.objectContaining({ "X-Hospital-ID": "hosp-1" }),
      }),
    );

    await approveKnowledgeDocument("doc-1", "hosp-1");
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/v1/staff/knowledge-documents/doc-1/approve",
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({
          "X-Hospital-ID": "hosp-1",
          "X-CSRF-Token": "csrf-tok-1",
        }),
      }),
    );

    const revoked = await revokeKnowledgeDocument("doc-1", "hosp-1");
    expect(revoked.status).toBe("revoked");
  });
});

describe("FE-05: Staff Portal RBAC & prototype notices", () => {
  it("blocks StaffKnowledgeView when hospital:settings:manage is missing and renders no fake articles", () => {
    const html = renderToStaticMarkup(
      <StaffWorkspaceContext.Provider value={makeWorkspace(["staff:access"])}>
        <StaffKnowledgeView />
      </StaffWorkspaceContext.Provider>,
    );

    expect(html).toContain('role="alert"');
    expect(html).toContain("does not have permission");
    expect(html).not.toContain("Outpatient Department Operating Hours");
  });

  it("blocks StaffMembershipsView when staff:read is missing and renders no fake users", () => {
    const html = renderToStaticMarkup(
      <StaffWorkspaceContext.Provider value={makeWorkspace(["staff:access"])}>
        <StaffMembershipsView />
      </StaffWorkspaceContext.Provider>,
    );

    expect(html).toContain('role="alert"');
    expect(html).toContain("does not have permission");
    expect(html).not.toContain("Dr. Priya Patel");
  });

  it("renders live StaffQueueView without fake tokens and real Hospital Settings form", () => {
    const queueHtml = renderToStaticMarkup(<StaffQueueView />);
    expect(queueHtml).toContain("Live Queue &amp; Check-in Control");
    expect(queueHtml).not.toContain("Ramesh Chandra Shah");

    const settingsHtml = renderToStaticMarkup(<StaffSettingsView />);
    expect(settingsHtml).toContain("Hospital Operational Settings");
    expect(settingsHtml).not.toContain("Prototype Preview");
  });
});
