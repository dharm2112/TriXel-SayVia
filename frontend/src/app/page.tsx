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

export const dynamic = "force-dynamic";

export default async function Home() {
  const apiBaseUrl = process.env.API_BASE_URL;

  let hospital: HospitalInfo = MOCK_HOSPITAL_INFO;
  let departments: Department[] = MOCK_DEPARTMENTS;
  let doctors: Doctor[] = MOCK_DOCTORS;
  let locations: Location[] = MOCK_LOCATIONS;

  if (apiBaseUrl) {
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
  }

  return (
    <KioskLayout
      hospital={hospital}
      departments={departments}
      doctors={doctors}
      locations={locations}
    />
  );
}
