"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { useStaffWorkspace } from "../../../staff-workspace";
import type { PatientProfile } from "@/lib/staff-contracts";

export default function PatientProfilePage() {
  const { patientId } = useParams<{ patientId: string }>();
  const { request, hasPermission, setError } = useStaffWorkspace();
  const [patient, setPatient] = useState<PatientProfile | null>(null);
  const [loadedPatientId, setLoadedPatientId] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const canRead = hasPermission("patients:read");
  const canUpdate = hasPermission("patients:update");
  const canReadAppointments = hasPermission("appointments:read");

  useEffect(() => {
    if (!canRead) return;
    let active = true;
    void request<PatientProfile>(`/api/v1/staff/patients/${patientId}`)
      .then((result) => {
        if (active) {
          setPatient(result);
          setLoadedPatientId(patientId);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setPatient(null);
          setLoadedPatientId(patientId);
          setError(error instanceof Error ? error.message : "Patient profile could not be loaded.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [canRead, patientId, request, setError]);

  async function updatePatient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const address = String(form.get("address") ?? "").trim();
    const emergencyName = String(form.get("emergency_contact_name") ?? "").trim();
    const emergencyMobile = String(form.get("emergency_contact_mobile") ?? "").trim();
    setSaving(true);
    setSaved(false);
    setError("");
    try {
      const updated = await request<PatientProfile>(
        `/api/v1/staff/patients/${patientId}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            full_name: String(form.get("full_name") ?? "").trim(),
            date_of_birth: String(form.get("date_of_birth") ?? ""),
            gender: String(form.get("gender") ?? ""),
            mobile_number: String(form.get("mobile_number") ?? "").trim(),
            email: email || null,
            address: address || null,
            emergency_contact_name: emergencyName || null,
            emergency_contact_mobile: emergencyMobile || null,
          }),
        },
      );
      setPatient(updated);
      setSaved(true);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Patient details could not be updated.");
    } finally {
      setSaving(false);
    }
  }

  if (!canRead) {
    return <p className="status-message" role="alert">Your role cannot access patient profiles.</p>;
  }
  if (loading || loadedPatientId !== patientId) {
    return <p role="status">Loading patient profile…</p>;
  }
  if (!patient) {
    return (
      <section className="content-section">
        <h1>Patient profile unavailable</h1>
        <p>The patient record was not found or is outside your hospital.</p>
        <Link href="/staff/patients">Return to patient search</Link>
      </section>
    );
  }

  return (
    <>
      <header className="content-section">
        <h1>{patient.full_name}</h1>
        <p>Patient ID: <code>{patient.patient_id}</code></p>
        <p>Status: {patient.status} · Date of birth: {patient.date_of_birth}</p>
        <Link href="/staff/patients">Back to patient search</Link>
      </header>

      <section className="content-section" aria-labelledby="patient-details-title">
        <h2 id="patient-details-title">Patient details</h2>
        {saved ? <p className="status-message" role="status">Patient details saved.</p> : null}
        {canUpdate ? (
          <form className="staff-form form-grid" onSubmit={updatePatient}>
            <label>
              Full name
              <input name="full_name" required maxLength={160} defaultValue={patient.full_name} />
            </label>
            <label>
              Date of birth
              <input name="date_of_birth" type="date" required defaultValue={patient.date_of_birth} />
            </label>
            <label>
              Gender
              <select name="gender" defaultValue={patient.gender} required>
                <option value="prefer_not_to_say">Prefer not to say</option>
                <option value="female">Female</option>
                <option value="male">Male</option>
                <option value="non_binary">Non-binary</option>
                <option value="other">Other</option>
              </select>
            </label>
            <label>
              Mobile number
              <input
                name="mobile_number"
                type="tel"
                required
                minLength={8}
                maxLength={24}
                defaultValue={patient.mobile_number}
              />
            </label>
            <label>
              Email
              <input name="email" type="email" maxLength={320} defaultValue={patient.email ?? ""} />
            </label>
            <label>
              Address
              <input name="address" maxLength={500} defaultValue={patient.address ?? ""} />
            </label>
            <label>
              Emergency contact name
              <input
                name="emergency_contact_name"
                maxLength={160}
                defaultValue={patient.emergency_contact_name ?? ""}
              />
            </label>
            <label>
              Emergency contact mobile
              <input
                name="emergency_contact_mobile"
                type="tel"
                maxLength={24}
                defaultValue={patient.emergency_contact_mobile ?? ""}
              />
            </label>
            <button type="submit" disabled={saving}>
              {saving ? "Saving…" : "Save patient details"}
            </button>
          </form>
        ) : (
          <dl className="patient-details">
            <div><dt>Gender</dt><dd>{patient.gender.replaceAll("_", " ")}</dd></div>
            <div><dt>Mobile</dt><dd>{patient.mobile_number}</dd></div>
            <div><dt>Email</dt><dd>{patient.email || "Not provided"}</dd></div>
            <div><dt>Address</dt><dd>{patient.address || "Not provided"}</dd></div>
            <div><dt>Emergency contact</dt><dd>{patient.emergency_contact_name || "Not provided"}</dd></div>
          </dl>
        )}
      </section>

      <section className="content-section" aria-labelledby="appointment-history-title">
        <h2 id="appointment-history-title">Appointment history</h2>
        {patient.appointments.length === 0 ? <p>No appointments recorded.</p> : null}
        <div className="directory-grid">
          {patient.appointments.map((appointment) => (
            <article className="content-card" key={appointment.appointment_id}>
              <h3>{appointment.department_name}</h3>
              <p>{appointment.doctor_name}</p>
              <p>{new Date(appointment.starts_at).toLocaleString()}</p>
              <p>Status: {appointment.status.replaceAll("_", " ")}</p>
              {canReadAppointments ? (
                <Link href={`/staff/appointments/${appointment.appointment_id}`}>
                  Appointment details
                </Link>
              ) : null}
            </article>
          ))}
        </div>
      </section>
    </>
  );
}
