/**
 * Hospital, Directory & Navigation API Service
 */

import { apiFetch } from "./client";
import { type HospitalInfo } from "@/lib/hospital-info";
import { type Department, type Doctor, type Location, type NavigationRoute } from "@/lib/directory";

export async function getHospitalInfo(baseUrl?: string): Promise<HospitalInfo> {
  return apiFetch<HospitalInfo>("/api/v1/hospital-info", { baseUrl });
}

export async function getDepartments(baseUrl?: string): Promise<Department[]> {
  return apiFetch<Department[]>("/api/v1/departments", { baseUrl });
}

export async function getDoctors(
  params?: { department_id?: string; specialty?: string },
  baseUrl?: string,
): Promise<Doctor[]> {
  const query = new URLSearchParams();
  if (params?.department_id) query.set("department_id", params.department_id);
  if (params?.specialty) query.set("specialty", params.specialty);
  const qStr = query.toString();
  return apiFetch<Doctor[]>(`/api/v1/doctors${qStr ? `?${qStr}` : ""}`, { baseUrl });
}

export async function getLocations(baseUrl?: string): Promise<Location[]> {
  return apiFetch<Location[]>("/api/v1/navigation/locations", { baseUrl });
}

export async function calculateRoute(
  request: {
    origin_location_id: string;
    destination_location_id: string;
    accessible_only: boolean;
  },
  baseUrl?: string,
): Promise<NavigationRoute> {
  return apiFetch<NavigationRoute>("/api/v1/navigation/routes", {
    method: "POST",
    body: JSON.stringify(request),
    baseUrl,
  });
}
