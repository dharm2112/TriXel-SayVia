"use client";

import { fetchWithTimeout } from "@/lib/fetch-utils";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { CalendarDays, Users, Stethoscope, Pill, Boxes, FlaskConical, Receipt, ChartColumn, PanelsTopLeft } from "lucide-react";
import { SayViaLogo } from "@/components/ui/sayvia-logo";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  getApiBaseUrl,
  readCsrfToken,
} from "@/lib/api/client";
import { login as apiLogin, logout as apiLogout } from "@/lib/api/auth.service";

export type Membership = {
  membership_id: string;
  hospital_id: string;
  hospital_name: string;
  role: string;
  is_active: boolean;
};

export type StaffIdentity = {
  user_id: string;
  display_name: string;
  email: string;
  memberships: Membership[];
};

export type StaffDashboard = {
  hospital_id: string;
  hospital_name: string;
  role: string;
  permissions: string[];
};

export type StaffWorkspaceContextValue = {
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
  loginWithPassword: (email: string, password: string) => Promise<void>;
  logoutUser: () => Promise<void>;
  refresh: () => Promise<void>;
};

export const StaffWorkspaceContext = createContext<StaffWorkspaceContextValue | null>(null);

function messageFromErrorResponse(payload: unknown): string | undefined {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) {
    return undefined;
  }
  const detail = (payload as Record<string, unknown>).detail;
  if (
    detail &&
    typeof detail === "object" &&
    "message" in detail &&
    typeof (detail as Record<string, unknown>).message === "string"
  ) {
    return (detail as Record<string, unknown>).message as string;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const firstError = detail[0] as Record<string, unknown> | undefined;
    if (firstError && typeof firstError.msg === "string") {
      return firstError.msg;
    }
  }
  return undefined;
}

interface StaffWorkspaceProps {
  children: ReactNode;
  standalone?: boolean;
}

export function StaffWorkspace({ children, standalone = true }: StaffWorkspaceProps) {
  const pathname = usePathname();
  const apiBaseUrl = getApiBaseUrl();
  const [identity, setIdentity] = useState<StaffIdentity | null>(null);
  const [hospitalId, setHospitalId] = useState("");
  const [dashboard, setDashboard] = useState<StaffDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const fetchSession = useCallback(async () => {
    try {
      setLoading(true);
      setError("");
      const response = await fetchWithTimeout(`${apiBaseUrl}/api/v1/auth/me`, {
        credentials: "include",
        cache: "no-store",
      });

      if (!response.ok) {
        setIdentity(null);
        setDashboard(null);
        setLoading(false);
        return;
      }

      const staffIdentity = (await response.json()) as StaffIdentity;
      setIdentity(staffIdentity);

      // Select active hospital if current selection is invalid
      const activeMemberships = staffIdentity.memberships.filter((m) => m.is_active);
      const defaultHospitalId = activeMemberships[0]?.hospital_id ?? "";

      setHospitalId((prev) => {
        if (prev && activeMemberships.some((m) => m.hospital_id === prev)) {
          return prev;
        }
        return defaultHospitalId;
      });
    } catch {
      setIdentity(null);
      setDashboard(null);
      setError("The staff service is currently unreachable.");
    } finally {
      setLoading(false);
    }
  }, [apiBaseUrl]);

  useEffect(() => {
    let active = true;
    fetchWithTimeout(`${apiBaseUrl}/api/v1/auth/me`, {
      credentials: "include",
      cache: "no-store",
    })
      .then(async (response) => {
        if (!active) return;
        if (!response.ok) {
          setIdentity(null);
          setDashboard(null);
          setLoading(false);
          return;
        }

        const staffIdentity = (await response.json()) as StaffIdentity;
        if (!active) return;
        setIdentity(staffIdentity);

        const activeMemberships = staffIdentity.memberships.filter((m) => m.is_active);
        const defaultHospitalId = activeMemberships[0]?.hospital_id ?? "";

        setHospitalId((prev) => {
          if (prev && activeMemberships.some((m) => m.hospital_id === prev)) {
            return prev;
          }
          return defaultHospitalId;
        });
        setLoading(false);
      })
      .catch(() => {
        if (!active) return;
        setIdentity(null);
        setDashboard(null);
        setError("The staff service is currently unreachable.");
        setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [apiBaseUrl]);

  // Fetch dashboard whenever hospitalId or identity changes
  useEffect(() => {
    if (!hospitalId || !identity) {
      return;
    }

    let active = true;
    void fetchWithTimeout(`${apiBaseUrl}/api/v1/staff/dashboard`, {
      credentials: "include",
      headers: { "X-Hospital-ID": hospitalId },
      cache: "no-store",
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
  }, [apiBaseUrl, hospitalId, identity]);

  const request = useCallback(
    async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
      const activeHospitalId = hospitalId;
      if (!activeHospitalId) {
        throw new Error("Select an active hospital membership first.");
      }
      const method = (init.method ?? "GET").toUpperCase();
      const headers = new Headers(init.headers);
      headers.set("X-Hospital-ID", activeHospitalId);
      if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
        headers.set("Content-Type", "application/json");
      }
      if (method !== "GET" && method !== "HEAD") {
        const csrfToken = readCsrfToken();
        if (csrfToken) {
          headers.set("X-CSRF-Token", csrfToken);
        }
      }

      const response = await fetchWithTimeout(`${apiBaseUrl}${path}`, {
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
        throw new Error(detailMessage ?? `The request failed with status ${response.status}.`);
      }

      if (response.status === 204) {
        return {} as T;
      }
      return (await response.json()) as T;
    },
    [apiBaseUrl, hospitalId],
  );

  const loginWithPassword = useCallback(
    async (email: string, password: string) => {
      try {
        setLoading(true);
        setError("");
        await apiLogin(email, password);
        await fetchSession();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Invalid email or password.");
        setLoading(false);
      }
    },
    [fetchSession],
  );

  const logoutUser = useCallback(async () => {
    try {
      setLoading(true);
      await apiLogout();
    } catch {
      // ignore
    } finally {
      setIdentity(null);
      setDashboard(null);
      setHospitalId("");
      setLoading(false);
    }
  }, []);

  const hasPermission = useCallback(
    (permission: string) => {
      return (
        dashboard?.hospital_id === hospitalId &&
        Boolean(dashboard?.permissions?.includes(permission))
      );
    },
    [dashboard, hospitalId],
  );

  const activeDashboard = dashboard?.hospital_id === hospitalId ? dashboard : null;
  const hospitalName = useMemo(() => {
    return (
      activeDashboard?.hospital_name ??
      identity?.memberships.find((m) => m.hospital_id === hospitalId)?.hospital_name ??
      ""
    );
  }, [activeDashboard, hospitalId, identity]);

  const value = useMemo<StaffWorkspaceContextValue>(
    () => ({
      apiBaseUrl,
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
      loginWithPassword,
      logoutUser,
      refresh: fetchSession,
    }),
    [
      apiBaseUrl,
      identity,
      activeDashboard,
      hospitalId,
      hospitalName,
      loading,
      error,
      request,
      hasPermission,
      loginWithPassword,
      logoutUser,
      fetchSession,
    ],
  );

  if (!standalone) {
    return (
      <StaffWorkspaceContext.Provider value={value}>
        {children}
      </StaffWorkspaceContext.Provider>
    );
  }

  return (
    <StaffWorkspaceContext.Provider value={value}>
      <main className="page-shell">
        <section className="hospital-card staff-card staff-workspace">
          <Link className="sv-staff-brand" href="/staff"><SayViaLogo size="sm" /> <span>Staff workspace</span></Link>
          {loading ? <p role="status">Checking your staff session…</p> : null}
          {error ? (
            <p className="status-message" role="alert">
              {error}
            </p>
          ) : null}
          {!loading && !identity ? (
            <div className="space-y-4 py-4">
              <p>Staff sign-in is required to access hospital records.</p>
              <Link
                href="/staff"
                className="inline-block px-4 py-2 rounded-xl bg-teal-800 text-white font-bold text-sm shadow-sm hover:bg-teal-700"
              >
                Go to Staff Sign-In
              </Link>
            </div>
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
                {[
                  { href: "/staff", title: "Staff portal", icon: PanelsTopLeft },
                  { href: "/staff/patients", title: "Patients", icon: Users, permission: "patients:read" },
                  { href: "/staff/appointments", title: "Appointments", icon: CalendarDays, permission: "appointments:read" },
                  { href: "/staff/doctor", title: "Doctor", icon: Stethoscope, permission: "clinical:read" },
                  { href: "/staff/pharmacy", title: "Pharmacy", icon: Pill, permission: "pharmacy:worklist:read" },
                  { href: "/staff/inventory", title: "Inventory", icon: Boxes, permission: "inventory:read" },
                  { href: "/staff/laboratory", title: "Laboratory", icon: FlaskConical, permission: "laboratory:worklist:read" },
                  { href: "/staff/billing", title: "Billing", icon: Receipt, permission: "billing:read" },
                  { href: "/staff/admin", title: "Admin", icon: ChartColumn, permission: "admin:overview:read" },
                ].map(({href, title, icon: Icon, permission}) => {
                  if (permission && !hasPermission(permission)) return null;
                  const current = pathname === href || (href !== "/staff" && pathname.startsWith(href + "/"));
                  return <Link key={href} href={href} aria-current={current ? "page" : undefined}>
                    <Icon aria-hidden="true" size={16} />{title}
                  </Link>;
                })}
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
    throw new Error("Staff workflow components must be inside StaffWorkspace.");
  }
  return value;
}
