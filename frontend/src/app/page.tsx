import { NavigationForm } from "@/app/navigation-form";
import Link from "next/link";
import {
  getDepartments,
  getDoctors,
  getLocations,
  type Department,
  type Doctor,
  type Location,
} from "@/lib/directory";
import { getHospitalInfo, type HospitalInfo } from "@/lib/hospital-info";

export const dynamic = "force-dynamic";

export default async function Home() {
  const apiBaseUrl = process.env.API_BASE_URL;

  if (!apiBaseUrl) {
    return <Unavailable message="The hospital information service is not configured." />;
  }

  let hospital: HospitalInfo | undefined;
  let departments: Department[] = [];
  let doctors: Doctor[] = [];
  let locations: Location[] = [];

  try {
    [hospital, departments, doctors, locations] = await Promise.all([
      getHospitalInfo(apiBaseUrl),
      getDepartments(apiBaseUrl),
      getDoctors(apiBaseUrl),
      getLocations(apiBaseUrl),
    ]);
  } catch (error) {
    console.error("Could not load hospital directory information.", error);
  }

  if (!hospital) {
    return (
      <Unavailable message="Hospital information is temporarily unavailable. Please ask reception for help." />
    );
  }

  return (
    <main className="page-shell">
      <section className="hospital-card" aria-labelledby="hospital-name">
        <p className="eyebrow">VoiceCare · Hospital information</p>
        <p className="staff-back-link">
          <Link href="/assistant">Talk to VoiceCare</Link> · <Link href="/staff">Staff login</Link>
        </p>
        <h1 id="hospital-name">{hospital.name}</h1>
        <p className="intro">
          Welcome. This information is from the hospital&apos;s configured profile.
        </p>

        <dl className="hospital-details">
          <div>
            <dt>Address</dt>
            <dd>{hospital.address}</dd>
          </div>
          <div>
            <dt>Contact</dt>
            <dd>{hospital.phone}</dd>
          </div>
          <div>
            <dt>Opening hours</dt>
            <dd>{hospital.opening_hours}</dd>
          </div>
          <div>
            <dt>Time zone</dt>
            <dd>{hospital.timezone}</dd>
          </div>
        </dl>

        <p className="demo-notice">
          Demonstration only — this site uses fictional hospital information.
        </p>
        <section className="content-section" aria-labelledby="departments-title">
          <h2 id="departments-title">Departments</h2>
          <div className="directory-grid">
            {departments.map((department) => (
              <article className="content-card" key={department.department_id}>
                <h3>{department.name}</h3>
                <p>{department.description}</p>
              </article>
            ))}
          </div>
        </section>
        <section className="content-section" aria-labelledby="doctors-title">
          <h2 id="doctors-title">Doctor directory</h2>
          <div className="directory-grid">
            {doctors.map((doctor) => (
              <article className="content-card" key={doctor.doctor_id}>
                <h3>{doctor.display_name}</h3>
                <p>{doctor.specialty}</p>
                <p>{doctor.profile_summary}</p>
                <small>Department: {doctor.department_name}</small>
              </article>
            ))}
          </div>
          <p className="demo-notice">
            Doctor profiles are fictional. Schedules and appointment availability are not shown.
          </p>
        </section>
        <NavigationForm locations={locations} />
      </section>
    </main>
  );
}

function Unavailable({ message }: { message: string }) {
  return (
    <main className="page-shell">
      <section className="hospital-card" aria-labelledby="page-title" role="alert">
        <p className="eyebrow">VoiceCare</p>
        <h1 id="page-title">Hospital information unavailable</h1>
        <p>{message}</p>
      </section>
    </main>
  );
}
