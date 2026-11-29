/**
 * FE-06: Targeted accessibility & language synchronization tests.
 * Runs in Vitest node environment using react-dom/server without new dependencies.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppointmentBookingFlow } from "@/components/kiosk/appointment-booking-flow";
import { DoctorDirectoryView } from "@/components/kiosk/doctor-directory-view";
import { FaqView } from "@/components/kiosk/faq-view";
import { KioskHeader } from "@/components/kiosk/kiosk-header";
import { KioskHome } from "@/components/kiosk/kiosk-home";
import { KioskInactivityModal } from "@/components/kiosk/kiosk-inactivity-modal";
import { NavigationMapView } from "@/components/kiosk/navigation-map-view";
import { QueueStatusView } from "@/components/kiosk/queue-status-view";
import {
  StaffWorkspaceContext,
  type StaffWorkspaceContextValue,
} from "@/app/staff/staff-workspace";
import { StaffAppointmentsView } from "@/components/staff/staff-appointments-view";
import { StaffPatientsView } from "@/components/staff/staff-patients-view";
import { StaffSettingsView } from "@/components/staff/staff-settings-view";
import { StaffShell } from "@/components/staff/staff-shell";
import {
  handleVoiceSphereKeyDown,
  VoiceSphere3D,
} from "@/components/voice/voice-sphere-3d";
import {
  MOCK_DEPARTMENTS,
  MOCK_DOCTORS,
  MOCK_HOSPITAL_INFO,
  MOCK_LOCATIONS,
} from "@/lib/mock-data";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("FE-06.2: VoiceSphere3D accessibility & reduced motion", () => {
  it("invokes onClick and prevents default on Enter and Space", () => {
    const onClick = vi.fn();
    const enterPrevent = vi.fn();
    handleVoiceSphereKeyDown(
      { key: "Enter", preventDefault: enterPrevent },
      onClick,
    );
    expect(enterPrevent).toHaveBeenCalledOnce();
    expect(onClick).toHaveBeenCalledOnce();

    const spacePrevent = vi.fn();
    handleVoiceSphereKeyDown(
      { key: " ", preventDefault: spacePrevent },
      onClick,
    );
    expect(spacePrevent).toHaveBeenCalledOnce();
    expect(onClick).toHaveBeenCalledTimes(2);
  });

  it("ignores unrelated keys without triggering onClick or preventDefault", () => {
    const onClick = vi.fn();
    const preventDefault = vi.fn();
    handleVoiceSphereKeyDown({ key: "Escape", preventDefault }, onClick);
    handleVoiceSphereKeyDown({ key: "Tab", preventDefault }, onClick);
    expect(preventDefault).not.toHaveBeenCalled();
    expect(onClick).not.toHaveBeenCalled();
  });

  it("renders role=button, tabindex=0, aria-label, and aria-pressed", () => {
    const html = renderToStaticMarkup(
      <VoiceSphere3D
        state="listening"
        ariaLabel="Tap to Stop Listening"
        ariaPressed={true}
      />,
    );
    expect(html).toContain('role="button"');
    expect(html).toContain('tabindex="0"');
    expect(html).toContain('aria-label="Tap to Stop Listening"');
    expect(html).toContain('aria-pressed="true"');
  });

  it("suppresses animate-pulse and animate-spin fallback animations when prefers-reduced-motion matches", () => {
    vi.stubGlobal("window", {
      matchMedia: vi.fn().mockReturnValue({
        matches: true,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }),
    });

    const listeningHtml = renderToStaticMarkup(
      <VoiceSphere3D state="listening" />,
    );
    const processingHtml = renderToStaticMarkup(
      <VoiceSphere3D state="processing" />,
    );

    expect(listeningHtml).toContain("voice-sphere-fallback");
    expect(listeningHtml).not.toContain("animate-pulse");
    expect(processingHtml).toContain("voice-sphere-fallback");
    expect(processingHtml).not.toContain("animate-spin");
  });
});

describe("FE-06.3: Header language attributes & semantic home button", () => {
  it("renders semantic home <button> and per-button lang attributes for Indic selectors", () => {
    const html = renderToStaticMarkup(
      <KioskHeader
        hospitalName={MOCK_HOSPITAL_INFO.name}
        language="en-IN"
        onLanguageChange={vi.fn()}
        onEmergencyClick={vi.fn()}
        onHomeClick={vi.fn()}
      />,
    );

    expect(html).toContain('<button type="button"');
    expect(html).toContain('aria-label="VoiceCare Home"');
    expect(html).toContain('lang="gu-IN"');
    expect(html).toContain('lang="hi-IN"');
    expect(html).toContain('lang="en-IN"');
  });
});

describe("FE-06.4: Kiosk form label associations & dialog ARIA", () => {
  it("associates KioskHome question input and consent checkbox labels", () => {
    const html = renderToStaticMarkup(
      <KioskHome
        hospital={MOCK_HOSPITAL_INFO}
        language="en-IN"
        onNavigateAction={vi.fn()}
        onEmergencyClick={vi.fn()}
      />,
    );

    expect(html).toContain('for="kiosk-text-input"');
    expect(html).toContain('id="kiosk-text-input"');
    expect(html).toContain('for="kiosk-voice-consent"');
    expect(html).toContain('id="kiosk-voice-consent"');
    expect(html).toContain('aria-label="Tap to Speak"');
  });

  it("associates NavigationMapView labels and adds keyboard attributes to SVG room nodes", () => {
    const html = renderToStaticMarkup(
      <NavigationMapView
        locations={MOCK_LOCATIONS}
        language="en-IN"
        onBack={vi.fn()}
      />,
    );

    expect(html).toContain('for="nav-origin"');
    expect(html).toContain('id="nav-origin"');
    expect(html).toContain('for="nav-destination"');
    expect(html).toContain('id="nav-destination"');
    expect(html).toContain('for="nav-accessible-route"');
    expect(html).toContain('id="nav-accessible-route"');
    expect(html).toContain('aria-label="Set destination to');
  });

  it("exposes labels on queue, doctor directory, and FAQ search inputs and dialog ARIA on inactivity modal", () => {
    const queueHtml = renderToStaticMarkup(
      <QueueStatusView language="en-IN" onBack={vi.fn()} />,
    );
    expect(queueHtml).toContain('for="queue-token-input"');
    expect(queueHtml).toContain('id="queue-token-input"');
    expect(queueHtml).toContain('aria-live="polite"');

    const doctorsHtml = renderToStaticMarkup(
      <DoctorDirectoryView
        doctors={MOCK_DOCTORS}
        departments={MOCK_DEPARTMENTS}
        language="en-IN"
        onSelectDoctorToBook={vi.fn()}
        onBack={vi.fn()}
      />,
    );
    expect(doctorsHtml).toContain('for="doctor-search-input"');
    expect(doctorsHtml).toContain('id="doctor-search-input"');

    const faqHtml = renderToStaticMarkup(
      <FaqView language="en-IN" onBack={vi.fn()} />,
    );
    expect(faqHtml).toContain('for="faq-search-input"');
    expect(faqHtml).toContain('id="faq-search-input"');

    const bookingHtml = renderToStaticMarkup(
      <AppointmentBookingFlow
        doctors={MOCK_DOCTORS}
        language="en-IN"
        onBack={vi.fn()}
      />,
    );
    expect(bookingHtml).toContain('aria-current="step"');

    const inactivityHtml = renderToStaticMarkup(
      <KioskInactivityModal
        isOpen={true}
        language="en-IN"
        onStayActive={vi.fn()}
        onTimeout={vi.fn()}
      />,
    );
    expect(inactivityHtml).toContain('role="dialog"');
    expect(inactivityHtml).toContain('aria-modal="true"');
    expect(inactivityHtml).toContain('aria-labelledby="inactivity-dialog-title"');
    expect(inactivityHtml).toContain('id="inactivity-dialog-title"');
  });
});

describe("FE-06.5: Staff portal form label associations & icon button names", () => {
  it("renders accessible labels across StaffShell, Appointments, Patients, and Settings views", () => {
    const workspaceValue: StaffWorkspaceContextValue = {
      apiBaseUrl: "",
      identity: {
        user_id: "user-1",
        display_name: "Dr. Priya Patel",
        email: "priya@voicecare.example",
        memberships: [
          {
            membership_id: "m-1",
            hospital_id: "hosp-1",
            hospital_name: "Main Hospital",
            role: "hospital_admin",
            is_active: true,
          },
          {
            membership_id: "m-2",
            hospital_id: "hosp-2",
            hospital_name: "Suburban Clinic",
            role: "receptionist",
            is_active: true,
          },
        ],
      },
      dashboard: {
        hospital_id: "hosp-1",
        hospital_name: "Main Hospital",
        role: "hospital_admin",
        permissions: ["patients:read", "appointments:read"],
      },
      hospitalId: "hosp-1",
      hospitalName: "Main Hospital",
      loading: false,
      error: "",
      setHospitalId: vi.fn(),
      request: vi.fn(),
      hasPermission: vi.fn().mockReturnValue(true),
      setError: vi.fn(),
      loginWithPassword: vi.fn(),
      logoutUser: vi.fn(),
      refresh: vi.fn(),
    };

    const shellHtml = renderToStaticMarkup(
      <StaffWorkspaceContext.Provider value={workspaceValue}>
        <StaffShell />
      </StaffWorkspaceContext.Provider>,
    );
    expect(shellHtml).toContain('aria-label="Close sidebar"');
    expect(shellHtml).toContain('for="staff-active-facility"');
    expect(shellHtml).toContain('id="staff-active-facility"');

    const aptHtml = renderToStaticMarkup(
      <StaffWorkspaceContext.Provider value={workspaceValue}>
        <StaffAppointmentsView />
      </StaffWorkspaceContext.Provider>,
    );
    expect(aptHtml).toContain('for="staff-apt-department"');
    expect(aptHtml).toContain('id="staff-apt-department"');
    expect(aptHtml).toContain('for="staff-apt-doctor"');
    expect(aptHtml).toContain('id="staff-apt-doctor"');
    expect(aptHtml).toContain('for="staff-apt-date"');
    expect(aptHtml).toContain('id="staff-apt-date"');

    const patientsHtml = renderToStaticMarkup(
      <StaffWorkspaceContext.Provider value={workspaceValue}>
        <StaffPatientsView />
      </StaffWorkspaceContext.Provider>,
    );
    expect(patientsHtml).toContain('for="staff-patient-search"');
    expect(patientsHtml).toContain('id="staff-patient-search"');

    const settingsHtml = renderToStaticMarkup(<StaffSettingsView />);
    expect(settingsHtml).toContain('for="staff-setting-hospital-name"');
    expect(settingsHtml).toContain('id="staff-setting-hospital-name"');
    expect(settingsHtml).toContain('for="staff-setting-emergency-ext"');
    expect(settingsHtml).toContain('id="staff-setting-emergency-ext"');
    expect(settingsHtml).toContain('for="staff-setting-opd-hours"');
    expect(settingsHtml).toContain('id="staff-setting-opd-hours"');
  });
});
