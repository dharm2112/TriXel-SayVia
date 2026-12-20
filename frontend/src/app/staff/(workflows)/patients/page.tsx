"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

import { useStaffWorkspace } from "../../staff-workspace";
import type { PatientProfile, PatientSummary } from "@/lib/staff-contracts";

function formValue(form: FormData, name: string): string {
  return String(form.get(name) ?? "").trim();
}

export default function PatientsPage() {
  const { request, hasPermission, setError } = useStaffWorkspace();
  const [searchType, setSearchType] = useState("patient_id");
  const [searchValue, setSearchValue] = useState("");
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [createdPatient, setCreatedPatient] = useState<PatientProfile | null>(null);
  const [searching, setSearching] = useState(false);
  const [registering, setRegistering] = useState(false);
  const [searched, setSearched] = useState(false);
  const canRead = hasPermission("patients:read");
  const canRegister = hasPermission("patients:register");

  async function searchPatients(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!searchValue.trim()) {
      setError("Enter a patient ID, name, or mobile number to search.");
      return;
    }
    setSearching(true);
    setError("");
    setPatients([]);
    setSearched(true);
    try {
      setPatients(
        await request<PatientSummary[]>("/api/v1/staff/patients/search", {
          method: "POST",
          body: JSON.stringify({ [searchType]: searchValue.trim() }),
        }),
      );
    } catch (error) {
      setError(error instanceof Error ? error.message : "Patient search failed.");
    } finally {
      setSearching(false);
    }
  }

  async function registerPatient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const email = formValue(form, "email");
    const address = formValue(form, "address");
    const emergencyName = formValue(form, "emergency_contact_name");
    const emergencyMobile = formValue(form, "emergency_contact_mobile");
    setRegistering(true);
    setError("");
    try {
      const patient = await request<PatientProfile>("/api/v1/staff/patients", {
        method: "POST",
        body: JSON.stringify({
          full_name: formValue(form, "full_name"),
          date_of_birth: formValue(form, "date_of_birth"),
          gender: formValue(form, "gender"),
          mobile_number: formValue(form, "mobile_number"),
          ...(email ? { email } : {}),
          ...(address ? { address } : {}),
          ...(emergencyName ? { emergency_contact_name: emergencyName } : {}),
          ...(emergencyMobile ? { emergency_contact_mobile: emergencyMobile } : {}),
        }),
      });
      setCreatedPatient(patient);
      setPatients((current) => [
        {
          patient_id: patient.patient_id,
          full_name: patient.full_name,
          date_of_birth: patient.date_of_birth,
          masked_mobile_number: `••••${patient.mobile_number.replace(/\D/g, "").slice(-4)}`,
          status: patient.status,
          created_at: patient.created_at,
        },
        ...current,
      ]);
      formElement.reset();
    } catch (error) {
      setError(error instanceof Error ? error.message : "Patient registration failed.");
    } finally {
      setRegistering(false);
    }
  }

  return (
    <>
      <header className="content-section">
        <h1>Patient records</h1>
        <p className="section-description">
          Search is limited to this hospital. Search results mask mobile numbers; open a
          profile only when needed for an authorised workflow.
        </p>
      </header>

      {canRead ? (
        <section className="content-section" aria-labelledby="patient-search-title">
          <h2 id="patient-search-title">Search patients</h2>
          <form className="staff-form form-grid" onSubmit={searchPatients}>
            <label>
              Search by
              <select
                value={searchType}
                onChange={(event) => setSearchType(event.target.value)}
              >
                <option value="patient_id">Patient ID</option>
                <option value="name">Name</option>
                <option value="mobile_number">Mobile number</option>
              </select>
            </label>
            <label>
              Search value
              <input
                value={searchValue}
                onChange={(event) => setSearchValue(event.target.value)}
                required
                minLength={searchType === "name" ? 2 : undefined}
                maxLength={160}
              />
            </label>
            <button type="submit" disabled={searching}>
              {searching ? "Searching…" : "Search"}
            </button>
          </form>

          <div className="directory-grid">
            {patients.map((patient) => (
              <article className="content-card" key={patient.patient_id}>
                <h3>{patient.full_name}</h3>
                <p>Patient ID: <code>{patient.patient_id}</code></p>
                <p>Date of birth: {patient.date_of_birth ?? "Not recorded"}</p>
                <p>Mobile: {patient.masked_mobile_number}</p>
                <Link href={`/staff/patients/${patient.patient_id}`}>Open profile</Link>
              </article>
            ))}
          </div>
          {searched && !searching && patients.length === 0 ? (
            <p className="demo-notice">No matching patients are currently displayed.</p>
          ) : null}
        </section>
      ) : (
        <p className="status-message" role="alert">
          Your staff role does not have permission to search patient records.
        </p>
      )}

      {canRegister ? (
        <section className="content-section" aria-labelledby="patient-register-title">
          <h2 id="patient-register-title">Register a patient</h2>
          <form className="staff-form form-grid" onSubmit={registerPatient}>
            <label>
              Full name
              <input name="full_name" required maxLength={160} autoComplete="name" />
            </label>
            <label>
              Date of birth
              <input name="date_of_birth" type="date" required />
            </label>
            <label>
              Gender
              <select name="gender" defaultValue="prefer_not_to_say" required>
                <option value="prefer_not_to_say">Prefer not to say</option>
                <option value="female">Female</option>
                <option value="male">Male</option>
                <option value="non_binary">Non-binary</option>
                <option value="other">Other</option>
              </select>
            </label>
            <label>
              Mobile number (international format)
              <input
                name="mobile_number"
                type="tel"
                required
                minLength={8}
                maxLength={24}
                placeholder="+919876543210"
                autoComplete="tel"
              />
            </label>
            <label>
              Email (optional)
              <input name="email" type="email" maxLength={320} autoComplete="email" />
            </label>
            <label>
              Address (optional)
              <input name="address" maxLength={500} autoComplete="street-address" />
            </label>
            <label>
              Emergency contact name (optional)
              <input name="emergency_contact_name" maxLength={160} />
            </label>
            <label>
              Emergency contact mobile (optional)
              <input name="emergency_contact_mobile" type="tel" maxLength={24} />
            </label>
            <button type="submit" disabled={registering}>
              {registering ? "Registering…" : "Register patient"}
            </button>
          </form>
          {createdPatient ? (
            <p className="status-message" role="status">
              Patient registered. ID: <code>{createdPatient.patient_id}</code>{" "}
              <Link href={`/staff/patients/${createdPatient.patient_id}`}>View profile</Link>
            </p>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
