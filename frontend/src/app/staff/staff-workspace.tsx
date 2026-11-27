"use client";

import Link from "next/link";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

type Membership = {
  membership_id: string;
  hospital_id: string;
  hospital_name: string;
  role: string;
  is_active: boolean;
};

type StaffIdentity = {
  user_id: string;
  display_name: string;
  email: string;
  memberships: Membership[];
};

type StaffDashboard = {
  hospital_id: string;
  hospital_name: string;
  role: string;
  permissions: string[];
};

type StaffWorkspaceContextValue = {
  apiBaseUrl: string;
  identity: StaffIdentity | null;
  dashboard: StaffDashboard | null;
  hospitalId: string;
  hospitalName: string;
  loading: boolean;
  error: string;
  setHospitalId: (value: string) => void;
  request: <T>(path: string, init?: RequestInit) => Promise<T>;
  hasPermission: (permission: string) => boolean;
  setError: (message: string) => void;
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const StaffWorkspaceContext = createContext<StaffWorkspaceContextValue | null>(
  null,
);

function messageFromErrorResponse(payload: unknown): string | undefined {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) {
    return undefined;
  }
  const detail = payload.detail;
  if (
    detail &&
    typeof detail === "object" &&
    "message" in detail &&
    typeof detail.message === "string"
  ) {
    return detail.message;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const firstError: unknown = detail[0];
    if (
      firstError &&
      typeof firstError === "object" &&
      "msg" in firstError &&
      typeof firstError.msg === "string"
    ) {
      return firstError.msg;
    }
  }
  return undefined;
}

function readCsrfToken(): string {
  const cookie = document.cookie
    .split("; ")
    .find((item) => item.startsWith("voicecare_csrf="));
  return cookie ? decodeURIComponent(cookie.slice("voicecare_csrf=".length)) : "";
}

export function StaffWorkspace({ children }: { children: ReactNode }) {
  const [identity, setIdentity] = useState<StaffIdentity | null>(null);
  const [hospitalId, setHospitalId] = useState("");
  const [dashboard, setDashboard] = useState<StaffDashboard | null>(null);
  const [loading, setLoading] = useState(Boolean(API_BASE_URL));
  const [error, setError] = useState(
    API_BASE_URL ? "" : "The staff API is not configured.",
  );

  useEffect(() => {
    if (!API_BASE_URL) return;
    let active = true;
    void fetch(`${API_BASE_URL}/api/v1/auth/me`, { credentials: "include" })
      .then(async (response) => {
        if (!active) return;
        if (!response.ok) {
          setIdentity(null);
          setLoading(false);
          return;
        }
        const staffIdentity = (await response.json()) as StaffIdentity;
        if (!active) return;
        setIdentity(staffIdentity);
        setHospitalId(
          staffIdentity.memberships.find((membership) => membership.is_active)
            ?.hospital_id ?? "",
        );
        setLoading(false);
      })
      .catch(() => {
        if (active) {
          setError("The staff service is currently unavailable.");
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!API_BASE_URL || !hospitalId || !identity) return;
    let active = true;
    void fetch(`${API_BASE_URL}/api/v1/staff/dashboard`, {
      credentials: "include",
      headers: { "X-Hospital-ID": hospitalId },
    })
      .then(async (response) => {
        if (!active) return;
        if (!response.ok) {
          setDashboard(null);
          setError("You do not have an active membership at this hospital.");
          return;
        }
        const result = (await response.json()) as StaffDashboard;
        if (active) {
          setDashboard(result);
          setError("");
        }
      })
      .catch(() => {
        if (active) {
          setDashboard(null);
          setError("The staff dashboard is currently unavailable.");
        }
      });
    return () => {
      active = false;
    };
  }, [hospitalId, identity]);

  const request = useCallback(
    async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
      if (!API_BASE_URL || !hospitalId) {
        throw new Error("Select an active hospital membership first.");
      }
      const method = (init.method ?? "GET").toUpperCase();
      const headers = new Headers(init.headers);
      headers.set("X-Hospital-ID", hospitalId);
      if (init.body) headers.set("Content-Type", "application/json");
      if (method !== "GET" && method !== "HEAD") {
        const csrfToken = readCsrfToken();
        if (!csrfToken) {
          throw new Error("Reload the page to refresh the security token.");
        }
        headers.set("X-CSRF-Token", csrfToken);
      }

      const response = await fetch(`${API_BASE_URL}${path}`, {
        ...init,
        method,
        headers,
        credentials: "include",
      });
      if (!response.ok) {
        let detailMessage: string | undefined;
        try {
          detailMessage = messageFromErrorResponse(await response.json());
        } catch {
          detailMessage = undefined;
        }
        throw new Error(
          detailMessage ?? `The request failed with status ${response.status}.`,
        );
      }
      return (await response.json()) as T;
    },
    [hospitalId],
  );

  const hasPermission = useCallback(
    (permission: string) =>
      (dashboard?.hospital_id === hospitalId &&
        dashboard.permissions.includes(permission)) ??
      false,
    [dashboard, hospitalId],
  );
  const activeDashboard =
    dashboard?.hospital_id === hospitalId ? dashboard : null;
  const hospitalName = useMemo(
    () =>
      activeDashboard?.hospital_name ??
      identity?.memberships.find((membership) => membership.hospital_id === hospitalId)
        ?.hospital_name ??
      "",
    [activeDashboard, hospitalId, identity],
  );
  const value = useMemo(
    () => ({
      apiBaseUrl: API_BASE_URL,
      identity,
      dashboard: activeDashboard,
      hospitalId,
      hospitalName,
      loading,
      error,
      setHospitalId,
      request,
      hasPermission,
      setError,
    }),
    [
      identity,
      activeDashboard,
      hospitalId,
      hospitalName,
      loading,
      error,
      request,
      hasPermission,
    ],
  );

  return (
    <StaffWorkspaceContext.Provider value={value}>
      <main className="page-shell">
        <section className="hospital-card staff-card staff-workspace">
          <p className="eyebrow">VoiceCare · Staff workflows</p>
          {loading ? <p role="status">Checking your staff session…</p> : null}
          {error ? <p className="status-message" role="alert">{error}</p> : null}
          {!loading && !identity ? (
            <p>
              Staff sign-in is required. <Link href="/staff">Go to staff sign-in</Link>
            </p>
          ) : null}
          {identity && identity.memberships.length === 0 ? (
            <p>No active hospital memberships are assigned to this account.</p>
          ) : null}
          {identity && identity.memberships.length > 1 ? (
            <label className="staff-hospital-select">
              Hospital
              <select
                value={hospitalId}
                onChange={(event) => setHospitalId(event.target.value)}
              >
                {identity.memberships.map((membership) => (
                  <option key={membership.membership_id} value={membership.hospital_id}>
                    {membership.hospital_name} · {membership.role.replaceAll("_", " ")}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {identity && dashboard ? (
            <>
              <p>
                Signed in as <strong>{identity.display_name}</strong> · {hospitalName}
              </p>
              <nav className="workflow-nav" aria-label="Staff workflows">
                <Link href="/staff/patients">Patients</Link>
                <Link href="/staff/appointments">Appointments</Link>
                <Link href="/staff">Staff portal</Link>
              </nav>
              <div key={hospitalId}>{children}</div>
            </>
          ) : null}
        </section>
      </main>
    </StaffWorkspaceContext.Provider>
  );
}

export function useStaffWorkspace(): StaffWorkspaceContextValue {
  const value = useContext(StaffWorkspaceContext);
  if (!value) {
    throw new Error("Staff workflow pages must be inside StaffWorkspace.");
  }
  return value;
}
