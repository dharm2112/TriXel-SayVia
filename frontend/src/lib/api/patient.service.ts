/**
 * Staff Patients API Service
 */

import { apiFetch } from "./client";
import {
  type PatientProfile,
  type PatientSummary,
  type PatientGender,
} from "@/lib/staff-contracts";

export interface PatientRegistrationData {
  full_name: string;
  date_of_birth: string; // YYYY-MM-DD
  gender: PatientGender;
  mobile_number: string; // International format, e.g. +919876543210
  email?: string | null;
  address?: string | null;
  emergency_contact_name?: string | null;
  emergency_contact_mobile?: string | null;
}

export interface PatientUpdateData {
  full_name?: string;
  date_of_birth?: string;
  gender?: PatientGender;
  mobile_number?: string;
  email?: string | null;
  address?: string | null;
  emergency_contact_name?: string | null;
  emergency_contact_mobile?: string | null;
  status?: "active" | "inactive";
}

export interface PatientSearchParams {
  patient_id?: string;
  name?: string;
  mobile_number?: string;
}

/**
 * Search patients by name, mobile, or ID within the active hospital context.
 * Returns masked mobile numbers for privacy compliance.
 */
export async function searchPatients(
  params: PatientSearchParams,
  hospitalId: string,
): Promise<PatientSummary[]> {
  return apiFetch<PatientSummary[]>("/api/v1/staff/patients/search", {
    method: "POST",
    hospitalId,
    body: JSON.stringify(params),
  });
}

/**
 * Registers a new patient.
 * Handles 409 POSSIBLE_DUPLICATE_PATIENT when identity matches existing records.
 */
export async function registerPatient(
  data: PatientRegistrationData,
  hospitalId: string,
): Promise<PatientSummary> {
  return apiFetch<PatientSummary>("/api/v1/staff/patients", {
    method: "POST",
    hospitalId,
    body: JSON.stringify(data),
  });
}

/**
 * Retrieves unmasked patient demographic profile and historical appointment history.
 */
export async function getPatientProfile(
  patientId: string,
  hospitalId: string,
): Promise<PatientProfile> {
  return apiFetch<PatientProfile>(`/api/v1/staff/patients/${patientId}`, {
    hospitalId,
  });
}

/**
 * Updates a patient's record.
 */
export async function updatePatient(
  patientId: string,
  data: PatientUpdateData,
  hospitalId: string,
): Promise<PatientSummary> {
  return apiFetch<PatientSummary>(`/api/v1/staff/patients/${patientId}`, {
    method: "PATCH",
    hospitalId,
    body: JSON.stringify(data),
  });
}
