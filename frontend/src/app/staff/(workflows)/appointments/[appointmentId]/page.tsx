"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { useStaffWorkspace } from "../../../staff-workspace";
import type { Appointment, AppointmentStatus } from "@/lib/staff-contracts";

export default function AppointmentDetailPage() {
  const { appointmentId } = useParams<{ appointmentId: string }>();
  const { request, hasPermission, setError } = useStaffWorkspace();
  const [appointment, setAppointment] = useState<Appointment | null>(null);
  const [loadedAppointmentId, setLoadedAppointmentId] = useState("");
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);
  const [notice, setNotice] = useState("");
  const canRead = hasPermission("appointments:read");
  const canCancel = hasPermission("appointments:cancel");
  const canUpdateStatus = hasPermission("appointments:status:update");
  const canReadPatients = hasPermission("patients:read");

  useEffect(() => {
    if (!canRead) return;
    let active = true;
    void Promise.resolve()
      .then(() =>
        request<Appointment>(`/api/v1/staff/appointments/${appointmentId}`),
      )
      .then((result) => {
        if (active) {
          setAppointment(result);
          setLoadedAppointmentId(appointmentId);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setAppointment(null);
          setLoadedAppointmentId(appointmentId);
          setError(error instanceof Error ? error.message : "Appointment could not be loaded.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [appointmentId, canRead, request, setError]);

  async function updateStatus(status: AppointmentStatus) {
    if (!appointment) return;
    setUpdating(true);
    setNotice("");
    setError("");
    try {
      const updated = await request<Appointment>(
        `/api/v1/staff/appointments/${appointment.appointment_id}/status`,
        { method: "PATCH", body: JSON.stringify({ status }) },
      );
      setAppointment(updated);
      setNotice(`Appointment status changed to ${status.replaceAll("_", " ")}.`);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Appointment status could not be updated.");
    } finally {
      setUpdating(false);
    }
  }

  async function cancelAppointment() {
    if (!appointment || !window.confirm("Cancel this appointment?")) return;
    setUpdating(true);
    setNotice("");
    setError("");
    try {
      const updated = await request<Appointment>(
        `/api/v1/staff/appointments/${appointment.appointment_id}/cancel`,
        { method: "POST" },
      );
      setAppointment(updated);
      setNotice("Appointment cancelled. Its time slot is available again.");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Appointment could not be cancelled.");
    } finally {
      setUpdating(false);
    }
  }

  if (!canRead) {
    return <p className="status-message" role="alert">Your role cannot access appointments.</p>;
  }
  if (loading || loadedAppointmentId !== appointmentId) {
    return <p role="status">Loading appointment…</p>;
  }
  if (!appointment) {
    return (
      <section className="content-section">
        <h1>Appointment unavailable</h1>
        <p>The appointment was not found or is outside your hospital.</p>
        <Link href="/staff/appointments">Return to appointments</Link>
      </section>
    );
  }

  const isActive = appointment.status === "scheduled" || appointment.status === "confirmed";

  return (
    <>
      <header className="content-section">
        <h1>Appointment details</h1>
        <p>Reference: <code>{appointment.appointment_id}</code></p>
        <p>Status: <strong>{appointment.status.replaceAll("_", " ")}</strong></p>
        {canReadPatients ? (
          <Link href={`/staff/patients/${appointment.patient_id}`}>
            Patient profile: {appointment.patient_name}
          </Link>
        ) : (
          <p>Patient: {appointment.patient_name}</p>
        )}
      </header>

      <section className="content-section patient-details" aria-label="Appointment information">
        <div><h2>Department</h2><p>{appointment.department_name}</p></div>
        <div><h2>Doctor</h2><p>{appointment.doctor_name}</p></div>
        <div><h2>Starts</h2><p>{new Date(appointment.starts_at).toLocaleString()}</p></div>
        <div><h2>Ends</h2><p>{new Date(appointment.ends_at).toLocaleString()}</p></div>
      </section>

      {notice ? <p className="status-message" role="status">{notice}</p> : null}
      {isActive && canCancel ? (
        <div className="staff-member-actions">
          {appointment.status === "scheduled" && canUpdateStatus ? (
            <button type="button" disabled={updating} onClick={() => void updateStatus("confirmed")}>
              Confirm appointment
            </button>
          ) : null}
          {appointment.status === "confirmed" && canUpdateStatus ? (
            <>
              <button type="button" disabled={updating} onClick={() => void updateStatus("completed")}>
                Mark completed
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={updating}
                onClick={() => void updateStatus("no_show")}
              >
                Mark no-show
              </button>
            </>
          ) : null}
          <button
            type="button"
            className="secondary-button"
            disabled={updating}
            onClick={() => void cancelAppointment()}
          >
            Cancel appointment
          </button>
        </div>
      ) : null}
      <p className="staff-back-link">
        <Link href="/staff/appointments">Return to appointments</Link>
      </p>
    </>
  );
}
