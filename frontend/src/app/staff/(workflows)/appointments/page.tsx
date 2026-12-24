"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useStaffWorkspace } from "../../staff-workspace";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import type {
  Appointment,
  AppointmentOptions,
  AppointmentSlot,
  PatientSummary,
} from "@/lib/staff-contracts";

function todayAsLocalDate(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(
    now.getDate(),
  ).padStart(2, "0")}`;
}

export default function AppointmentsPage() {
  const { hospitalId, request, hasPermission, setError } = useStaffWorkspace();
  const [options, setOptions] = useState<AppointmentOptions>({
    departments: [],
    doctors: [],
  });
  const [slots, setSlots] = useState<AppointmentSlot[]>([]);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [patientMatches, setPatientMatches] = useState<PatientSummary[]>([]);
  const [patientId, setPatientId] = useState("");
  const [slotDate, setSlotDate] = useState(todayAsLocalDate);
  const [departmentId, setDepartmentId] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [selectedSlotId, setSelectedSlotId] = useState("");
  const [loadingSlots, setLoadingSlots] = useState(true);
  const [loadingAppointments, setLoadingAppointments] = useState(true);
  const [booking, setBooking] = useState(false);
  const canRead = hasPermission("appointments:read");
  const canBook = hasPermission("appointments:book");

  useEffect(() => {
    if (!canRead) return;
    let active = true;
    void request<AppointmentOptions>("/api/v1/staff/appointment-options")
      .then((result) => {
        if (active) setOptions(result);
      })
      .catch((error: unknown) => {
        if (active) setError(error instanceof Error ? error.message : "Scheduling options failed to load.");
      });
    return () => {
      active = false;
    };
  }, [canRead, request, setError]);

  useEffect(() => {
    if (!canRead || !slotDate) return;
    let active = true;
    const query = new URLSearchParams({ date: slotDate });
    if (departmentId) query.set("department_id", departmentId);
    if (doctorId) query.set("doctor_id", doctorId);
    void request<AppointmentSlot[]>(`/api/v1/staff/appointment-slots?${query.toString()}`)
      .then((result) => {
        if (active) {
          setSlots(result);
          setSelectedSlotId("");
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setSlots([]);
          setError(error instanceof Error ? error.message : "Availability could not be loaded.");
        }
      })
      .finally(() => {
        if (active) setLoadingSlots(false);
      });
    return () => {
      active = false;
    };
  }, [canRead, departmentId, doctorId, request, setError, slotDate]);

  useEffect(() => {
    if (!canRead || !slotDate) return;
    let active = true;
    const query = new URLSearchParams({ date: slotDate });
    void request<Appointment[]>(`/api/v1/staff/appointments?${query.toString()}`)
      .then((result) => {
        if (active) setAppointments(result);
      })
      .catch((error: unknown) => {
        if (active) {
          setAppointments([]);
          setError(error instanceof Error ? error.message : "Appointment list failed to load.");
        }
      })
      .finally(() => {
        if (active) setLoadingAppointments(false);
      });
    return () => {
      active = false;
    };
  }, [canRead, request, setError, slotDate]);

  async function findPatient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalizedId = patientId.trim();
    if (!normalizedId) {
      setError("Enter a patient ID before searching.");
      return;
    }
    setError("");
    try {
      const matches = await request<PatientSummary[]>(
        "/api/v1/staff/patients/search",
        {
          method: "POST",
          body: JSON.stringify({ patient_id: normalizedId }),
        },
      );
      setPatientMatches(matches);
      if (matches.length === 0) setError("No patient with that ID was found at this hospital.");
    } catch (error) {
      setPatientMatches([]);
      setError(error instanceof Error ? error.message : "Patient lookup failed.");
    }
  }

  async function bookAppointment() {
    const patient = patientMatches.find((match) => match.patient_id === patientId.trim());
    const slot = slots.find((item) => item.slot_id === selectedSlotId);
    if (!patient || !slot) {
      setError("Find a patient and choose an available time slot first.");
      return;
    }
    setBooking(true);
    setError("");
    try {
      const created = await request<Appointment>("/api/v1/staff/appointments", {
        method: "POST",
        body: JSON.stringify({
          patient_id: patient.patient_id,
          department_id: slot.department_id,
          doctor_id: slot.doctor_id,
          slot_id: slot.slot_id,
        }),
      });
      setAppointments((current) => [created, ...current]);
      setSlots((current) => current.filter((item) => item.slot_id !== slot.slot_id));
      setSelectedSlotId("");
      setError("");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Appointment could not be booked.");
    } finally {
      setBooking(false);
    }
  }

  const availableDoctors = options.doctors.filter(
    (doctor) => !departmentId || doctor.department_id === departmentId,
  );

  if (!canRead) {
    return (
      <section className="content-section">
        <h1>Appointments</h1>
        <p className="status-message" role="alert">
          Your staff role does not have permission to access appointment workflows.
        </p>
      </section>
    );
  }

  return (
    <>
      <header className="content-section">
        <h1>Appointments</h1>
        <p className="section-description">
          Only configured slots are shown. Demo availability is fictional and must not be used
          for real-world scheduling.
        </p>
      </header>

      <section className="content-section" aria-labelledby="slot-search-title">
        <h2 id="slot-search-title">Find an available appointment</h2>
        <div className="staff-form form-grid">
          <label>
            Appointment date
            <input
              type="date"
              required
              value={slotDate}
              onChange={(event) => {
                setSlotDate(event.target.value);
                setLoadingSlots(true);
                setLoadingAppointments(true);
              }}
            />
          </label>
          <label>
            Department
            <select
              value={departmentId}
              onChange={(event) => {
                setDepartmentId(event.target.value);
                setDoctorId("");
                setLoadingSlots(true);
              }}
            >
              <option value="">All departments</option>
              {options.departments.map((department) => (
                <option key={department.department_id} value={department.department_id}>
                  {department.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Doctor
            <select
              value={doctorId}
              onChange={(event) => {
                setDoctorId(event.target.value);
                setLoadingSlots(true);
              }}
            >
              <option value="">All doctors</option>
              {availableDoctors.map((doctor) => (
                <option key={doctor.doctor_id} value={doctor.doctor_id}>
                  {doctor.display_name} · {doctor.specialty}
                </option>
              ))}
            </select>
          </label>
        </div>

        {loadingSlots && slotDate ? <p role="status">Loading available times…</p> : null}
        {!loadingSlots && slotDate && slots.length === 0 ? (
          <p>No configured appointment slots are available for this date.</p>
        ) : null}
        {!slotDate ? <p>Select a date to view available times.</p> : null}
        <div className="staff-form">
          <div className="slot-list" role="radiogroup" aria-label="Available appointment times">
            {!loadingSlots ? slots.map((slot) => (
              <label className="slot-option" key={slot.slot_id}>
                <input
                  type="radio"
                  name="slot"
                  value={slot.slot_id}
                  checked={selectedSlotId === slot.slot_id}
                  onChange={() => setSelectedSlotId(slot.slot_id)}
                  disabled={!canBook}
                />
                <span>
                  {new Date(slot.starts_at).toLocaleString()} · {slot.doctor_name} ·{" "}
                  {slot.department_name}
                  {slot.is_demo_schedule ? <strong> · Fictional demo schedule</strong> : null}
                </span>
              </label>
            )) : null}
          </div>
          {canBook ? (
            <>
              <form className="staff-form patient-lookup" onSubmit={findPatient}>
                <label>
                  Patient ID
                  <input
                    value={patientId}
                    onChange={(event) => {
                      setPatientId(event.target.value);
                      setPatientMatches([]);
                    }}
                    required
                    aria-describedby="patient-lookup-help"
                  />
                </label>
                <button type="submit">Find patient</button>
                <small id="patient-lookup-help">
                  The patient must already be registered at this hospital.
                </small>
                {patientMatches.map((patient) => (
                  <p className="status-message" role="status" key={patient.patient_id}>
                    Selected: {patient.full_name} · {patient.masked_mobile_number}
                  </p>
                ))}
              </form>
              <button
                type="button"
                onClick={() => void bookAppointment()}
                disabled={booking || !selectedSlotId || !patientMatches.length}
              >
                {booking ? "Booking…" : "Book selected appointment"}
              </button>
            </>
          ) : (
            <p>Your role can view schedules but cannot book appointments.</p>
          )}
        </div>
      </section>

      <section className="content-section" aria-labelledby="appointment-list-title">
        <h2 id="appointment-list-title">Appointments for {slotDate}</h2>
        {loadingAppointments && slotDate ? <p role="status">Loading appointments…</p> : null}
        {!slotDate ? <p>Select a date to view appointments.</p> : null}
        {!loadingAppointments && slotDate && appointments.length === 0 ? (
          <p>No appointments are listed for this date.</p>
        ) : null}
        <div className="directory-grid">
          {!loadingAppointments ? appointments.map((appointment) => (
            <article className="content-card" key={appointment.appointment_id}>
              <h3>{appointment.patient_name}</h3>
              <p>{appointment.department_name} · {appointment.doctor_name}</p>
              <p>{new Date(appointment.starts_at).toLocaleTimeString()}</p>
              <p>Status: {appointment.status.replaceAll("_", " ")}</p>
              <Link href={`/staff/appointments/${appointment.appointment_id}`}>
                Appointment details
              </Link>
            </article>
          )) : null}
        </div>
      </section>
      <div className="mt-6">
        <SayviaCopilotPanel
          roleContext="receptionist"
          hospitalId={hospitalId}
          compact
          title="SAYVIA Reception Copilot"
          subtitle="Check doctor availability, open slots, and hospital information"
        />
      </div>
    </>
  );
}
