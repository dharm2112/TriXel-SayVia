import { SayViaLanding } from "@/components/landing/sayvia-landing";
import {
  getDepartments,
  getDoctors,
  type Department,
  type Doctor,
} from "@/lib/directory";
import { getHospitalInfo, type HospitalInfo } from "@/lib/hospital-info";
import {
  MOCK_DEPARTMENTS,
  MOCK_DOCTORS,
  MOCK_HOSPITAL_INFO,
} from "@/lib/mock-data";
import { getApiBaseUrl } from "@/lib/api/client";

export const dynamic = "force-dynamic";

export default async function Home() {
  const apiBaseUrl = getApiBaseUrl();

  let hospital: HospitalInfo = MOCK_HOSPITAL_INFO;
  let departments: Department[] = MOCK_DEPARTMENTS;
  let doctors: Doctor[] = MOCK_DOCTORS;

  try {
    const [apiHospital, apiDepts, apiDocs] = await Promise.all([
      getHospitalInfo(apiBaseUrl).catch(() => MOCK_HOSPITAL_INFO),
      getDepartments(apiBaseUrl).catch(() => MOCK_DEPARTMENTS),
      getDoctors(apiBaseUrl).catch(() => MOCK_DOCTORS),
    ]);
    if (apiHospital) hospital = apiHospital;
    if (apiDepts && apiDepts.length > 0) departments = apiDepts;
    if (apiDocs && apiDocs.length > 0) doctors = apiDocs;
  } catch (err) {
    console.warn("Could not reach backend API, using configured prototype baseline.", err);
  }

  return (
    <SayViaLanding
      hospital={hospital}
      departments={departments}
      doctors={doctors}
    />
  );
}
