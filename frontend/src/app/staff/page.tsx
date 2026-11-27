"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import Link from "next/link";

type Membership = {
  membership_id: string;
  hospital_id: string;
  hospital_name: string;
  role: StaffRole;
  is_active: boolean;
};

type StaffIdentity = {
  user_id: string;
  display_name: string;
  email: string;
  memberships: Membership[];
};

type StaffRole =
  | "hospital_admin"
  | "receptionist"
  | "doctor"
  | "laboratory_staff"
  | "pharmacist"
  | "emergency_staff";

type Dashboard = {
  display_name: string;
  hospital_id: string;
  hospital_name: string;
  role: StaffRole;
  permissions: string[];
};

type StaffMember = {
  membership_id: string;
  user_id: string;
  display_name: string;
  email: string;
  role: StaffRole;
  is_active: boolean;
  account_active: boolean;
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL;
const developmentLoginEnabled =
  process.env.NEXT_PUBLIC_VOICECARE_DEV_AUTH === "true";
const roles: StaffRole[] = [
  "hospital_admin",
  "receptionist",
  "doctor",
  "laboratory_staff",
  "pharmacist",
  "emergency_staff",
];

function isStaffRole(value: string): value is StaffRole {
  return roles.some((role) => role === value);
}

export default function StaffPage() {
  const [identity, setIdentity] = useState<StaffIdentity | null>(null);
  const [hospitalId, setHospitalId] = useState("");
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [staffMembers, setStaffMembers] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(Boolean(API_BASE_URL));
  const [message, setMessage] = useState(
    API_BASE_URL ? "" : "The staff API is not configured.",
  );

  const loadAdminMemberships = useCallback(async () => {
    if (!API_BASE_URL || !hospitalId) return;
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/staff/memberships`, {
        credentials: "include",
        headers: { "X-Hospital-ID": hospitalId },
      });
      if (!response.ok) {
        setStaffMembers([]);
        return;
      }
      setStaffMembers((await response.json()) as StaffMember[]);
    } catch {
      setMessage("Staff membership information could not be loaded.");
    }
  }, [hospitalId]);

  useEffect(() => {
    if (!API_BASE_URL) return;
    let active = true;
    void fetch(`${API_BASE_URL}/api/v1/auth/me`, { credentials: "include" })
      .then(async (response) => {
        if (!active) return;
        if (!response.ok) {
          setIdentity(null);
          return;
        }
        const staffIdentity = (await response.json()) as StaffIdentity;
        if (!active) return;
        setIdentity(staffIdentity);
        setHospitalId(
          (current) => current || staffIdentity.memberships[0]?.hospital_id || "",
        );
      })
      .catch(() => {
        if (active) setMessage("The staff service is currently unavailable.");
      })
      .finally(() => {
        if (active) setLoading(false);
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
          setMessage("You do not have an active membership at this hospital.");
          return;
        }
        const staffDashboard = (await response.json()) as Dashboard;
        if (!active) return;
        setDashboard(staffDashboard);
        setMessage("");
        if (staffDashboard.role === "hospital_admin") {
          const membershipsResponse = await fetch(
            `${API_BASE_URL}/api/v1/staff/memberships`,
            {
              credentials: "include",
              headers: { "X-Hospital-ID": hospitalId },
            },
          );
          if (!active) return;
          setStaffMembers(
            membershipsResponse.ok
              ? ((await membershipsResponse.json()) as StaffMember[])
              : [],
          );
        } else {
          setStaffMembers([]);
        }
      })
      .catch(() => {
        if (active) setMessage("The staff dashboard is currently unavailable.");
      });
    return () => {
      active = false;
    };
  }, [hospitalId, identity]);

  async function signInWithDevelopmentAccount() {
    if (!API_BASE_URL) return;
    setMessage("");
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/dev-login`, {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok) {
        setMessage("Development sign-in is unavailable.");
        return;
      }
      const identityResponse = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
        credentials: "include",
      });
      if (identityResponse.ok) {
        const staffIdentity = (await identityResponse.json()) as StaffIdentity;
        setIdentity(staffIdentity);
        setHospitalId(staffIdentity.memberships[0]?.hospital_id || "");
      }
    } catch {
      setMessage("The staff service is currently unavailable.");
    }
  }

  async function signOut() {
    if (!API_BASE_URL) return;
    const csrfToken = document.cookie
      .split("; ")
      .find((cookie) => cookie.startsWith("voicecare_csrf="))
      ?.split("=")[1];
    if (!csrfToken) {
      setMessage("Sign-out could not be verified. Reload the page and try again.");
      return;
    }

    const response = await fetch(`${API_BASE_URL}/api/v1/auth/logout`, {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": decodeURIComponent(csrfToken) },
    });
    if (response.ok) {
      setIdentity(null);
      setDashboard(null);
      setHospitalId("");
      setMessage("You have signed out.");
    } else {
      setMessage("Sign-out could not be completed.");
    }
  }

  async function addStaffMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!API_BASE_URL || !hospitalId) return;

    const form = event.currentTarget;
    const formData = new FormData(form);
    const csrfToken = document.cookie
      .split("; ")
      .find((cookie) => cookie.startsWith("voicecare_csrf="))
      ?.split("=")[1];
    if (!csrfToken) {
      setMessage("The request could not be verified. Reload the page and try again.");
      return;
    }

    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/staff/memberships`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrfToken),
          "X-Hospital-ID": hospitalId,
        },
        body: JSON.stringify({
          oidc_issuer: formData.get("oidc_issuer"),
          oidc_subject: formData.get("oidc_subject"),
          email: formData.get("email"),
          display_name: formData.get("display_name"),
          role: formData.get("role"),
        }),
      });
      if (!response.ok) {
        setMessage("Staff membership could not be created. Check the identity details and permissions.");
        return;
      }
      form.reset();
      setMessage("Staff membership created.");
      await loadAdminMemberships();
    } catch {
      setMessage("The staff service is currently unavailable.");
    }
  }

  async function changeMembership(member: StaffMember, action: "role" | "active") {
    if (!API_BASE_URL || !hospitalId) return;
    const csrfToken = document.cookie
      .split("; ")
      .find((cookie) => cookie.startsWith("voicecare_csrf="))
      ?.split("=")[1];
    if (!csrfToken) {
      setMessage("The request could not be verified. Reload the page and try again.");
      return;
    }

    const body =
      action === "active"
        ? { is_active: !member.is_active }
        : { role: window.prompt("Enter one of the listed staff roles:", member.role) };
    if ("role" in body && (!body.role || !isStaffRole(body.role))) {
      setMessage("Choose a valid role to continue.");
      return;
    }

    const response = await fetch(
      `${API_BASE_URL}/api/v1/staff/memberships/${member.membership_id}`,
      {
        method: "PATCH",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrfToken),
          "X-Hospital-ID": hospitalId,
        },
        body: JSON.stringify(body),
      },
    );
    if (!response.ok) {
      setMessage("The membership change was not permitted.");
      return;
    }
    setMessage("Membership updated.");
    await loadAdminMemberships();
  }

  async function changeAccountStatus(member: StaffMember) {
    if (!API_BASE_URL || !hospitalId) return;
    const csrfToken = document.cookie
      .split("; ")
      .find((cookie) => cookie.startsWith("voicecare_csrf="))
      ?.split("=")[1];
    if (!csrfToken) {
      setMessage("The request could not be verified. Reload the page and try again.");
      return;
    }

    const response = await fetch(
      `${API_BASE_URL}/api/v1/staff/users/${member.user_id}/status`,
      {
        method: "PATCH",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrfToken),
          "X-Hospital-ID": hospitalId,
        },
        body: JSON.stringify({ is_active: !member.account_active }),
      },
    );
    if (!response.ok) {
      setMessage("The shared account could not be changed. For staff at multiple hospitals, update this hospital membership instead.");
      return;
    }
    setMessage("Staff account status updated.");
    await loadAdminMemberships();
  }

  return (
    <main className="page-shell">
      <section className="hospital-card staff-card" aria-labelledby="staff-title">
        <p className="eyebrow">VoiceCare · Staff portal</p>
        <h1 id="staff-title">Staff sign-in</h1>
        {loading ? <p>Checking your session…</p> : null}
        {message ? <p className="status-message" role="status">{message}</p> : null}

        {!loading && !identity ? (
          <div className="staff-login-actions">
            {developmentLoginEnabled ? (
              <button type="button" onClick={signInWithDevelopmentAccount}>
                Sign in with local development account
              </button>
            ) : null}
            {!developmentLoginEnabled ? (
              <a
                className="staff-button"
                href={API_BASE_URL ? `${API_BASE_URL}/api/v1/auth/oidc/login` : "#"}
                aria-disabled={!API_BASE_URL}
              >
                Continue with hospital sign-in
              </a>
            ) : null}
            <p className="demo-notice">
              Staff accounts are verified by the configured identity provider. No password is stored by VoiceCare.
            </p>
          </div>
        ) : null}

        {identity ? (
          <div className="staff-dashboard">
            <div className="staff-heading">
              <p>Signed in as <strong>{identity.display_name}</strong> ({identity.email})</p>
              <button type="button" className="secondary-button" onClick={signOut}>
                Sign out
              </button>
            </div>

            {identity.memberships.length === 0 ? (
              <p>No active hospital memberships are assigned to this account.</p>
            ) : (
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
            )}

            {dashboard ? (
              <>
                <section className="content-section" aria-labelledby="dashboard-title">
                  <h2 id="dashboard-title">{dashboard.role.replaceAll("_", " ")} dashboard</h2>
                  <p>{dashboard.hospital_name}</p>
                  <h3>Available permissions</h3>
                  <ul className="permission-list">
                    {dashboard.permissions.map((permission) => (
                      <li key={permission}>{permission.replaceAll(":", " · ")}</li>
                    ))}
                  </ul>
                  {dashboard.permissions.includes("patients:read") ||
                  dashboard.permissions.includes("appointments:read") ? (
                    <nav className="workflow-nav" aria-label="Available staff workflows">
                      {dashboard.permissions.includes("patients:read") ? (
                        <Link href="/staff/patients">Patient records</Link>
                      ) : null}
                      {dashboard.permissions.includes("appointments:read") ? (
                        <Link href="/staff/appointments">Appointments</Link>
                      ) : null}
                    </nav>
                  ) : null}
                  <p className="demo-notice">
                    Patient registration and appointment workflows use fictional demo data.
                    Clinical, laboratory, pharmacy, and emergency workflows are not implemented.
                  </p>
                </section>

                {dashboard.role === "hospital_admin" ? (
                  <section className="content-section" aria-labelledby="staff-management-title">
                    <h2 id="staff-management-title">Hospital staff memberships</h2>
                    <form className="staff-form" onSubmit={addStaffMember}>
                      <label>
                        Identity provider issuer
                        <input name="oidc_issuer" required maxLength={512} />
                      </label>
                      <label>
                        Identity provider subject
                        <input name="oidc_subject" required maxLength={255} />
                      </label>
                      <label>
                        Staff email
                        <input name="email" type="email" required maxLength={320} />
                      </label>
                      <label>
                        Staff display name
                        <input name="display_name" required maxLength={160} />
                      </label>
                      <label>
                        Role
                        <select name="role" defaultValue="receptionist">
                          {roles.map((role) => (
                            <option key={role} value={role}>
                              {role.replaceAll("_", " ")}
                            </option>
                          ))}
                        </select>
                      </label>
                      <button type="submit">Add staff membership</button>
                    </form>

                    <div className="staff-members">
                      {staffMembers.map((member) => (
                        <article className="content-card" key={member.membership_id}>
                          <h3>{member.display_name}</h3>
                          <p>{member.email} · {member.role.replaceAll("_", " ")}</p>
                          <p>Account: {member.account_active ? "active" : "inactive"}</p>
                          <p>Membership: {member.is_active ? "active" : "inactive"}</p>
                          {member.user_id !== identity.user_id ? (
                            <div className="staff-member-actions">
                              <button type="button" onClick={() => changeMembership(member, "role")}>
                                Change role
                              </button>
                              <button
                                type="button"
                                className="secondary-button"
                                onClick={() => changeMembership(member, "active")}
                              >
                                {member.is_active ? "Deactivate" : "Reactivate"}
                              </button>
                              <button
                                type="button"
                                className="secondary-button"
                                onClick={() => changeAccountStatus(member)}
                              >
                                {member.account_active ? "Deactivate account" : "Activate account"}
                              </button>
                            </div>
                          ) : null}
                        </article>
                      ))}
                    </div>
                  </section>
                ) : null}
              </>
            ) : null}
          </div>
        ) : null}

        <p className="staff-back-link">
          <Link href="/">Return to hospital information</Link>
        </p>
      </section>
    </main>
  );
}
