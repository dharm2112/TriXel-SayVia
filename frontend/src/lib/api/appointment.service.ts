/**
 * Staff Appointments & Scheduling API Service
 */

import { apiFetch } from "./client";
import {
  type Appointment,
  type AppointmentOptions,
  type AppointmentSlot,
  type AppointmentStatus,
} from "@/lib/staff-contracts";

export interface AppointmentSlotFilter {
  date?: string; // YYYY-MM-DD
  department_id?: string;
  doctor_id?: string;
}

export interface AppointmentFilter {
  patient_id?: string;
  doctor_id?: string;
  date?: string;
}

export interface AppointmentCreateData {
  patient_id: string;
  department_id: string;
  doctor_id: string;
  slot_id: string;
}

/**
 * Retrieves department and doctor options for appointment scheduling.
 */
export async function getAppointmentOptions(hospitalId: string): Promise<AppointmentOptions> {
  return apiFetch<AppointmentOptions>("/api/v1/staff/appointment-options", {
    hospitalId,
  });
}

/**
 * Retrieves available appointment slots for a given date, doctor, or department.
 */
export async function getAvailableSlots(
  params: AppointmentSlotFilter,
  hospitalId: string,
): Promise<AppointmentSlot[]> {
  const query = new URLSearchParams();
  if (params.date) query.set("date", params.date);
  if (params.department_id) query.set("department_id", params.department_id);
  if (params.doctor_id) query.set("doctor_id", params.doctor_id);
  const qStr = query.toString();

  return apiFetch<AppointmentSlot[]>(
    `/api/v1/staff/appointment-slots${qStr ? `?${qStr}` : ""}`,
    { hospitalId },
  );
}

/**
 * Books an appointment in a designated slot.
 * Enforces single reservation per slot; returns 409 SLOT_UNAVAILABLE on conflict.
 */
export async function bookAppointment(
  data: AppointmentCreateData,
  hospitalId: string,
): Promise<Appointment> {
  return apiFetch<Appointment>("/api/v1/staff/appointments", {
    method: "POST",
    hospitalId,
    body: JSON.stringify(data),
  });
}

/**
 * Lists appointments matching filter criteria.
 */
export async function listAppointments(
  filter: AppointmentFilter = {},
  hospitalId: string,
): Promise<Appointment[]> {
  const query = new URLSearchParams();
  if (filter.patient_id) query.set("patient_id", filter.patient_id);
  if (filter.doctor_id) query.set("doctor_id", filter.doctor_id);
  if (filter.date) query.set("date", filter.date);
  const qStr = query.toString();

  return apiFetch<Appointment[]>(
    `/api/v1/staff/appointments${qStr ? `?${qStr}` : ""}`,
    { hospitalId },
  );
}

/**
 * Retrieves single appointment details.
 */
export async function getAppointment(
  appointmentId: string,
  hospitalId: string,
): Promise<Appointment> {
  return apiFetch<Appointment>(`/api/v1/staff/appointments/${appointmentId}`, {
    hospitalId,
  });
}

/**
 * Cancels an appointment and releases its assigned slot back to availability.
 */
export async function cancelAppointment(
  appointmentId: string,
  hospitalId: string,
): Promise<Appointment> {
  return apiFetch<Appointment>(`/api/v1/staff/appointments/${appointmentId}/cancel`, {
    method: "POST",
    hospitalId,
  });
}

/**
 * Updates an appointment's status (confirmed, completed, or no_show).
 */
export async function updateAppointmentStatus(
  appointmentId: string,
  status: Exclude<AppointmentStatus, "scheduled" | "cancelled">,
  hospitalId: string,
): Promise<Appointment> {
  return apiFetch<Appointment>(`/api/v1/staff/appointments/${appointmentId}/status`, {
    method: "PATCH",
    hospitalId,
    body: JSON.stringify({ status }),
  });
}
