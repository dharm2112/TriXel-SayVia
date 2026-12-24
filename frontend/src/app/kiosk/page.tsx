import { KioskLayout } from "@/components/kiosk/kiosk-layout";
import {
  getDepartments,
  getDoctors,
  getLocations,
  type Department,
  type Doctor,
  type Location,
} from "@/lib/directory";
import { getHospitalInfo, type HospitalInfo } from "@/lib/hospital-info";
import {
  MOCK_DEPARTMENTS,
  MOCK_DOCTORS,
  MOCK_HOSPITAL_INFO,
  MOCK_LOCATIONS,
} from "@/lib/mock-data";
import { getApiBaseUrl } from "@/lib/api/client";

export const dynamic = "force-dynamic";

export default async function KioskPage({ searchParams }: PageProps<"/kiosk">) {
  const { view } = await searchParams;
  const screen = (["doctors", "booking", "queue", "navigation", "faqs"] as const).find(key => key === view) ?? "home";
  const apiBaseUrl = getApiBaseUrl();

  let hospital: HospitalInfo = MOCK_HOSPITAL_INFO;
  let departments: Department[] = MOCK_DEPARTMENTS;
  let doctors: Doctor[] = MOCK_DOCTORS;
  let locations: Location[] = MOCK_LOCATIONS;

  try {
    const [apiHospital, apiDepts, apiDocs, apiLocs] = await Promise.all([
      getHospitalInfo(apiBaseUrl).catch(() => MOCK_HOSPITAL_INFO),
      getDepartments(apiBaseUrl).catch(() => MOCK_DEPARTMENTS),
      getDoctors(apiBaseUrl).catch(() => MOCK_DOCTORS),
      getLocations(apiBaseUrl).catch(() => MOCK_LOCATIONS),
    ]);
    if (apiHospital) hospital = apiHospital;
    if (apiDepts && apiDepts.length > 0) departments = apiDepts;
    if (apiDocs && apiDocs.length > 0) doctors = apiDocs;
    if (apiLocs && apiLocs.length > 0) locations = apiLocs;
  } catch (err) {
    console.warn("Could not reach backend API, using configured prototype baseline.", err);
  }

  return (
    <KioskLayout
      key={screen}
      initialScreen={screen}
      hospital={hospital}
      departments={departments}
      doctors={doctors}
      locations={locations}
    />
  );
}
