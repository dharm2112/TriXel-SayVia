import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";
import type { VoiceLanguage } from "@/lib/voice";

export interface TimelineStep {
  step: string;
  label: string;
  completed: boolean;
  current: boolean;
  timestamp: string | null;
}

export interface TrackingNotificationState {
  has_email: boolean;
  masked_email: string | null;
  email_verified: boolean;
  consent_enabled: boolean;
}

export interface PrivateTrackingView {
  tracking_reference: string;
  hospital_name: string;
  appointment_status: string;
  doctor_id: string;
  doctor_name: string;
  doctor_specialty: string;
  department_name: string;
  starts_at: string;
  ends_at: string;
  token_number: string | null;
  queue_status: string;
  queue_date: string | null;
  current_serving_token: string | null;
  patients_ahead: number;
  estimated_wait_minutes: number;
  estimated_wait_range: string;
  queue_paused: boolean;
  pause_reason: string | null;
  delay_minutes: number;
  check_in_available?: boolean;
  check_in_opens_at?: string | null;
  check_in_unavailable_reason?: string | null;
  timeline: TimelineStep[];
  pharmacy?: {
    pharmacy_reference: string;
    fulfillment_status: string;
    pharmacy_choice: string;
    medicine_ready_notify_consent?: boolean;
  } | null;
  notifications: TrackingNotificationState;
}

export interface TrackingRescheduleSlot {
  slot_id: string;
  doctor_id: string;
  doctor_name: string;
  department_name: string;
  starts_at: string;
  ends_at: string;
}

export interface TrackingExchangeResponse {
  session_token: string;
  tracking: PrivateTrackingView;
}

async function parseErrorMessage(res: Response, fallback: string): Promise<string> {
  const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
  return body?.detail?.message || fallback;
}

export async function exchangeTrackingCredential(params: {
  trackingReference: string;
  trackingSecret: string;
}): Promise<TrackingExchangeResponse> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/exchange",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tracking_reference: params.trackingReference.trim().toUpperCase(),
        tracking_secret: params.trackingSecret.trim(),
      }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Tracking reference or credential is invalid or expired."));
  }
  return (await res.json()) as TrackingExchangeResponse;
}

export async function fetchMyTracking(sessionToken: string): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me",
    {
      headers: { "X-Tracking-Session": sessionToken },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Tracking session expired."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function clearTrackingSession(sessionToken: string): Promise<void> {
  await fetchWithTimeout(
    "/api/v1/tracking/me",
    {
      method: "DELETE",
      headers: { "X-Tracking-Session": sessionToken },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  ).catch(() => undefined);
}

export async function selfCheckInTracking(sessionToken: string): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/check-in",
    {
      method: "POST",
      headers: { "X-Tracking-Session": sessionToken },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not complete check-in."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function cancelViaTracking(sessionToken: string): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/cancel",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tracking-Session": sessionToken,
      },
      body: JSON.stringify({ confirm: true }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not cancel appointment."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function enrollTrackingEmail(
  sessionToken: string,
  params: { email: string; consentEnabled: boolean; locale: VoiceLanguage },
): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/notifications/email",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tracking-Session": sessionToken,
      },
      body: JSON.stringify({
        email: params.email.trim(),
        consent_enabled: params.consentEnabled,
        locale: params.locale,
      }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not save email address."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function verifyTrackingEmailOtp(
  sessionToken: string,
  code: string,
): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/notifications/verify",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tracking-Session": sessionToken,
      },
      body: JSON.stringify({ code: code.trim() }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Verification code was incorrect or expired."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function updateTrackingConsent(
  sessionToken: string,
  consentEnabled: boolean,
): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/notifications/consent",
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "X-Tracking-Session": sessionToken,
      },
      body: JSON.stringify({ consent_enabled: consentEnabled }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not update alert preference."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function fetchTrackingWsTicket(sessionToken: string): Promise<string> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/ws-ticket",
    {
      method: "POST",
      headers: { "X-Tracking-Session": sessionToken },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not issue live WebSocket ticket."));
  }
  const data = (await res.json()) as { ws_ticket: string };
  return data.ws_ticket;
}

export async function fetchTrackingSlots(sessionToken: string): Promise<TrackingRescheduleSlot[]> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/slots",
    {
      headers: { "X-Tracking-Session": sessionToken },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not load available slots."));
  }
  return (await res.json()) as TrackingRescheduleSlot[];
}

export async function rescheduleViaTracking(
  sessionToken: string,
  slotId: string,
): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/reschedule",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tracking-Session": sessionToken,
      },
      body: JSON.stringify({ slot_id: slotId, confirm: true }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not reschedule appointment."));
  }
  return (await res.json()) as PrivateTrackingView;
}

export async function recoverTrackingAccess(email: string, tokenHint?: string): Promise<string> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/recover",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: email.trim(),
        ...(tokenHint?.trim() ? { token_hint: tokenHint.trim().toUpperCase() } : {}),
      }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not process recovery request."));
  }
  const data = (await res.json()) as { message: string };
  return data.message;
}

export async function verifyTrackingRecovery(params: {
  email: string;
  code: string;
}): Promise<TrackingExchangeResponse> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/recover/verify",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: params.email.trim(),
        code: params.code.trim(),
      }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Recovery code is invalid or expired."));
  }
  return (await res.json()) as TrackingExchangeResponse;
}

export async function updatePharmacyNotificationConsent(
  sessionToken: string,
  consentEnabled: boolean,
): Promise<PrivateTrackingView> {
  const res = await fetchWithTimeout(
    "/api/v1/tracking/me/notifications/pharmacy",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tracking-Session": sessionToken,
      },
      body: JSON.stringify({ consent_enabled: consentEnabled }),
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res, "Could not update pharmacy notification preference."));
  }
  return (await res.json()) as PrivateTrackingView;
}
