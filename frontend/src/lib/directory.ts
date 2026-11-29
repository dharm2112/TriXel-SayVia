import { z } from "zod";
import { fetchWithTimeout } from "@/lib/fetch-utils";

const DepartmentSchema = z
  .object({
    department_id: z.uuid(),
    name: z.string().min(1),
    description: z.string().min(1),
  })
  .strict();

const DoctorSchema = z
  .object({
    doctor_id: z.uuid(),
    department_id: z.uuid(),
    department_name: z.string().min(1),
    display_name: z.string().min(1),
    specialty: z.string().min(1),
    profile_summary: z.string().min(1),
  })
  .strict();

export const LocationSchema = z
  .object({
    location_id: z.uuid(),
    floor_name: z.string().min(1),
    name: z.string().min(1),
    kind: z.string().min(1),
    x: z.number().int(),
    y: z.number().int(),
  })
  .strict();

export const RouteRequestSchema = z
  .object({
    origin_location_id: z.uuid(),
    destination_location_id: z.uuid(),
    accessible_only: z.boolean(),
  })
  .strict();

export const RouteResponseSchema = z
  .object({
    steps: z.array(
      z
        .object({
          location_id: z.uuid(),
          location_name: z.string().min(1),
          floor_name: z.string().min(1),
          distance_from_previous_meters: z.number().int().nonnegative(),
        })
        .strict(),
    ),
    total_distance_meters: z.number().int().nonnegative(),
    accessible_only: z.boolean(),
  })
  .strict();

export type Department = z.infer<typeof DepartmentSchema>;
export type Doctor = z.infer<typeof DoctorSchema>;
export type Location = z.infer<typeof LocationSchema>;
export type NavigationRoute = z.infer<typeof RouteResponseSchema>;

async function getApiList<T>(
  apiBaseUrl: string,
  path: string,
  schema: z.ZodType<T[]>,
): Promise<T[]> {
  const response = await fetchWithTimeout(new URL(path, apiBaseUrl), { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Hospital directory request failed with status ${response.status}.`);
  }

  const result = schema.safeParse(await response.json());
  if (!result.success) {
    throw new Error("Hospital directory response did not match the expected format.");
  }
  return result.data;
}

export function getDepartments(apiBaseUrl: string): Promise<Department[]> {
  return getApiList(apiBaseUrl, "/api/v1/departments", z.array(DepartmentSchema));
}

export function getDoctors(apiBaseUrl: string): Promise<Doctor[]> {
  return getApiList(apiBaseUrl, "/api/v1/doctors", z.array(DoctorSchema));
}

export function getLocations(apiBaseUrl: string): Promise<Location[]> {
  return getApiList(apiBaseUrl, "/api/v1/navigation/locations", z.array(LocationSchema));
}
