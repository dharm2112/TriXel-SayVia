import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  cancelViaTracking,
  clearTrackingSession,
  enrollTrackingEmail,
  exchangeTrackingCredential,
  fetchMyTracking,
  selfCheckInTracking,
  updateTrackingConsent,
  verifyTrackingEmailOtp,
} from "./tracking-api";

const mockView = {
  tracking_reference: "SV-2026-ABC123",
  hospital_name: "SayVia Demo Hospital",
  appointment_status: "confirmed",
  doctor_id: "d1",
  doctor_name: "Dr. Shah",
  doctor_specialty: "Cardiology",
  department_name: "Cardiology",
  starts_at: "2026-12-20T10:00:00Z",
  ends_at: "2026-12-20T10:30:00Z",
  token_number: "A-104",
  queue_status: "waiting",
  queue_date: "2026-12-20",
  current_serving_token: "A-101",
  patients_ahead: 2,
  estimated_wait_minutes: 20,
  estimated_wait_range: "15–25 min",
  queue_paused: false,
  pause_reason: null,
  delay_minutes: 0,
  timeline: [],
  notifications: {
    has_email: false,
    masked_email: null,
    email_verified: false,
    consent_enabled: false,
  },
};

describe("tracking-api", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("exchanges credential, fetches tracking, checks in, and manages email notifications", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ session_token: "tok-1", tracking: mockView }), { status: 200 }),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify(mockView), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(mockView), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(mockView), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(mockView), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(mockView), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(mockView), { status: 200 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    vi.stubGlobal("fetch", fetchMock);

    const ex = await exchangeTrackingCredential({
      trackingReference: "sv-2026-abc123",
      trackingSecret: "secret-0123456789abcdef",
    });
    expect(ex.session_token).toBe("tok-1");

    const view = await fetchMyTracking("tok-1");
    expect(view.token_number).toBe("A-104");

    await selfCheckInTracking("tok-1");
    await enrollTrackingEmail("tok-1", { email: "a@b.com", consentEnabled: true, locale: "en-IN" });
    await verifyTrackingEmailOtp("tok-1", "123456");
    await updateTrackingConsent("tok-1", false);
    await cancelViaTracking("tok-1");
    await clearTrackingSession("tok-1");

    expect(fetchMock).toHaveBeenCalledTimes(8);
  });
});
