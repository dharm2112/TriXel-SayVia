import { getHospitalInfo, type HospitalInfo } from "@/lib/hospital-info";

export const dynamic = "force-dynamic";

export default async function Home() {
  const apiBaseUrl = process.env.API_BASE_URL;

  if (!apiBaseUrl) {
    return <Unavailable message="The hospital information service is not configured." />;
  }

  let hospital: HospitalInfo | undefined;

  try {
    hospital = await getHospitalInfo(apiBaseUrl);
  } catch (error) {
    console.error("Could not load hospital information.", error);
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
