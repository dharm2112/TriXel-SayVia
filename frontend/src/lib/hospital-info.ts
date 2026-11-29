import { z } from "zod";
import { fetchWithTimeout } from "@/lib/fetch-utils";

export const HospitalInfoSchema = z
  .object({
    hospital_id: z.uuid(),
    name: z.string().min(1),
    address: z.string().min(1),
    phone: z.string().min(1),
    opening_hours: z.string().min(1),
    timezone: z.string().min(1),
    created_at: z.string().min(1),
    updated_at: z.string().min(1),
  })
  .strict();

export type HospitalInfo = z.infer<typeof HospitalInfoSchema>;

export async function getHospitalInfo(apiBaseUrl: string): Promise<HospitalInfo> {
  const response = await fetchWithTimeout(new URL("/api/v1/hospital-info", apiBaseUrl), {
    cache: "no-store",
  });

  if (!response.ok) {
    throw new Error(`Hospital information request failed with status ${response.status}.`);
  }

  const result = HospitalInfoSchema.safeParse(await response.json());
  if (!result.success) {
    throw new Error("Hospital information response did not match the expected format.");
  }

  return result.data;
}
