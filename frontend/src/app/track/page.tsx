"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Bell,
  BellOff,
  CalendarClock,
  CheckCircle2,
  Clock,
  KeyRound,
  LogOut,
  Mail,
  PauseCircle,
  Pill,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";

import { connectQueueWebSocket } from "@/lib/queue-api";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import { QueueTicket } from "@/components/tracking/queue-ticket";
import {
  cancelViaTracking,
  clearTrackingSession,
  enrollTrackingEmail,
  exchangeTrackingCredential,
  fetchMyTracking,
  fetchTrackingSlots,
  fetchTrackingWsTicket,
  recoverTrackingAccess,
  rescheduleViaTracking,
  selfCheckInTracking,
  updatePharmacyNotificationConsent,
  updateTrackingConsent,
  verifyTrackingEmailOtp,
  verifyTrackingRecovery,
  type PrivateTrackingView,
  type TrackingRescheduleSlot,
} from "@/lib/tracking-api";
import { fetchPatientTrackingBilling, type BillingInvoiceRecord } from "@/lib/billing-api";
import { fetchPatientTrackingDiagnostics } from "@/lib/laboratory-api";
import type { VoiceLanguage } from "@/lib/voice";

const TRACKING_SESSION_KEY = "sayvia.trackingSessionToken";
const PENDING_EXCHANGE_KEY = "sayvia.trackingPendingExchange";

const TRACK_COPY: Record<
  VoiceLanguage,
  {
    back: string;
    signOut: string;
    title: string;
    subtitle: string;
    refLabel: string;
    secretLabel: string;
    openBtn: string;
    opening: string;
    lostTitle: string;
    lostPlaceholder: string;
    recoverBtn: string;
    yourToken: string;
    aheadSuffix: string;
    scheduledHint: string;
    estWait: string;
    nowServing: string;
    paused: string;
    delayed: string;
    liveLabel: string;
    reconnectingLabel: string;
    pollingLabel: string;
    staleHint: string;
    refresh: string;
    checkInNow: string;
    checkInUnavailable: string;
    reschedule: string;
    cancelAppt: string;
    confirmCancel: string;
    keepAppt: string;
    timeline: string;
    alertsTitle: string;
    alertsSub: string;
    alertsVerified: string;
    alertsEnabled: string;
    alertsDisabled: string;
    changeEmail: string;
    saveOtp: string;
    verifyOtp: string;
    otpPlaceholder: string;
  }
> = {
  "en-IN": {
    back: "Back to SayVia",
    signOut: "Clear & Sign Out",
    title: "Track your visit",
    subtitle: "Enter your tracking reference and private key from your appointment receipt.",
    refLabel: "Tracking Reference",
    secretLabel: "Private Tracking Key",
    openBtn: "Open live tracker",
    opening: "Verifying…",
    lostTitle: "Lost your tracking reference?",
    lostPlaceholder: "Enter your verified appointment email",
    recoverBtn: "Send recovery link",
    yourToken: "Your token",
    aheadSuffix: "patients ahead",
    scheduledHint: "Not checked in yet",
    estWait: "Estimated wait",
    nowServing: "Currently serving",
    paused: "Doctor queue paused",
    delayed: "min delay",
    liveLabel: "Live updates active",
    reconnectingLabel: "Reconnecting…",
    pollingLabel: "Auto-refreshing every 15s",
    staleHint: "Live stream reconnecting — tap Refresh for the latest status.",
    refresh: "Refresh",
    checkInNow: "Check in now",
    checkInUnavailable: "Check-in unavailable yet",
    reschedule: "Reschedule",
    cancelAppt: "Cancel appointment",
    confirmCancel: "Confirm cancellation",
    keepAppt: "Keep appointment",
    timeline: "Visit progress",
    alertsTitle: "Near-turn email alerts",
    alertsSub: "Optional: receive one email when 2 patients are ahead of you.",
    alertsVerified: "Verified",
    alertsEnabled: "Email alerts enabled",
    alertsDisabled: "Alerts paused",
    changeEmail: "Change email",
    saveOtp: "Save & Send OTP",
    verifyOtp: "Verify code",
    otpPlaceholder: "6-digit code",
  },
  "hi-IN": {
    back: "SayVia पर वापस जाएं",
    signOut: "सत्र साफ़ करें",
    title: "अपनी विज़िट ट्रैक करें",
    subtitle: "अपनी रसीद से ट्रैकिंग नंबर और निजी कुंजी दर्ज करें।",
    refLabel: "ट्रैकिंग नंबर",
    secretLabel: "निजी ट्रैकिंग कुंजी",
    openBtn: "लाइव ट्रैकर खोलें",
    opening: "जांच हो रही है…",
    lostTitle: "ट्रैकिंग नंबर खो गया?",
    lostPlaceholder: "अपना सत्यापित ईमेल दर्ज करें",
    recoverBtn: "रिकवरी लिंक भेजें",
    yourToken: "आपका टोकन",
    aheadSuffix: "मरीज़ आगे हैं",
    scheduledHint: "अभी चेक-इन नहीं हुआ",
    estWait: "अनुमानित प्रतीक्षा",
    nowServing: "वर्तमान टोकन",
    paused: "डॉक्टर की कतार रुकी है",
    delayed: "मिनट देरी",
    liveLabel: "लाइव अपडेट चालू",
    reconnectingLabel: "पुनः जुड़ रहा है…",
    pollingLabel: "हर 15 सेकंड में रीफ़्रेश",
    staleHint: "लाइव कनेक्शन धीमा है — ताज़ा स्थिति के लिए रीफ़्रेश दबाएं।",
    refresh: "रीफ़्रेश",
    checkInNow: "अभी चेक-इन करें",
    checkInUnavailable: "चेक-इन अभी उपलब्ध नहीं है",
    reschedule: "समय बदलें",
    cancelAppt: "अपॉइंटमेंट रद्द करें",
    confirmCancel: "रद्द करने की पुष्टि करें",
    keepAppt: "अपॉइंटमेंट रखें",
    timeline: "विज़िट प्रगति",
    alertsTitle: "बारी आने की ईमेल सूचना",
    alertsSub: "वैकल्पिक: जब आपसे आगे 2 मरीज़ हों तब एक ईमेल पाएं।",
    alertsVerified: "सत्यापित",
    alertsEnabled: "ईमेल सूचना चालू",
    alertsDisabled: "सूचना बंद",
    changeEmail: "ईमेल बदलें",
    saveOtp: "सहेजें और OTP भेजें",
    verifyOtp: "कोड सत्यापित करें",
    otpPlaceholder: "6 अंकों का कोड",
  },
  "gu-IN": {
    back: "SayVia પર પાછા જાઓ",
    signOut: "સત્ર સાફ કરો",
    title: "તમારી મુલાકાત ટ્રૅક કરો",
    subtitle: "તમારી રસીદ પરનો ટ્રેકિંગ નંબર અને ખાનગી કી દાખલ કરો.",
    refLabel: "ટ્રેકિંગ નંબર",
    secretLabel: "ખાનગી ટ્રેકિંગ કી",
    openBtn: "લાઇવ ટ્રેકર ખોલો",
    opening: "ચકાસાઈ રહ્યું છે…",
    lostTitle: "ટ્રેકિંગ નંબર ખોવાઈ ગયો?",
    lostPlaceholder: "તમારો ચકાસાયેલ ઈમેલ દાખલ કરો",
    recoverBtn: "રિકવરી લિંક મોકલો",
    yourToken: "તમારો ટોકન",
    aheadSuffix: "દર્દીઓ આગળ છે",
    scheduledHint: "હજુ ચેક-ઇન થયું નથી",
    estWait: "અંદાજિત રાહ",
    nowServing: "હાલ ચાલુ ટોકન",
    paused: "ડૉક્ટરની કતાર રોકાયેલી છે",
    delayed: "મિનિટ મોડું",
    liveLabel: "લાઇવ અપડેટ ચાલુ",
    reconnectingLabel: "ફરીથી જોડાઈ રહ્યું છે…",
    pollingLabel: "દર 15 સેકન્ડે રિફ્રેશ",
    staleHint: "લાઇવ કનેક્શન ધીમું છે — તાજી સ્થિતિ માટે રિફ્રેશ દબાવો.",
    refresh: "રિફ્રેશ",
    checkInNow: "હમણાં ચેક-ઇન કરો",
    checkInUnavailable: "ચેક-ઇન હજુ ઉપલબ્ધ નથી",
    reschedule: "સમય બદલો",
    cancelAppt: "મુલાકાત રદ કરો",
    confirmCancel: "રદ કરવાની ખાતરી કરો",
    keepAppt: "મુલાકાત રાખો",
    timeline: "મુલાકાત પ્રગતિ",
    alertsTitle: "વારો આવવાની ઈમેલ સૂચના",
    alertsSub: "વૈકલ્પિક: તમારી આગળ 2 દર્દીઓ હોય ત્યારે એક ઈમેલ મેળવો.",
    alertsVerified: "ચકાસાયેલ",
    alertsEnabled: "ઈમેલ સૂચના ચાલુ",
    alertsDisabled: "સૂચના બંધ",
    changeEmail: "ઈમેલ બદલો",
    saveOtp: "સાચવો અને OTP મોકલો",
    verifyOtp: "કોડ ચકાસો",
    otpPlaceholder: "6 અંકનો કોડ",
  },
};

function TrackPageInner() {
  const searchParams = useSearchParams();
  const initialRef = searchParams.get("ref") ?? "";

  const [language, setLanguage] = useState<VoiceLanguage>("en-IN");
  const [trackingRef, setTrackingRef] = useState(initialRef);
  const [trackingSecret, setTrackingSecret] = useState("");
  const [sessionToken, setSessionToken] = useState<string | null>(null);
  const [tracking, setTracking] = useState<PrivateTrackingView | null>(null);
  const [wsStatus, setWsStatus] = useState<"connected" | "reconnecting" | "polling">("connected");

  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const [emailInput, setEmailInput] = useState("");
  const [editingEmail, setEditingEmail] = useState(false);
  const [otpInput, setOtpInput] = useState("");
  const [confirmCancel, setConfirmCancel] = useState(false);

  const [showRecover, setShowRecover] = useState(false);
  const [recoverEmail, setRecoverEmail] = useState("");
  const [recoverSent, setRecoverSent] = useState(false);
  const [recoverCode, setRecoverCode] = useState("");

  const [showReschedule, setShowReschedule] = useState(false);
  const [slots, setSlots] = useState<TrackingRescheduleSlot[]>([]);
  const [selectedSlotId, setSelectedSlotId] = useState("");

  const copy = TRACK_COPY[language];
  const [patientBilling, setPatientBilling] = useState<Awaited<ReturnType<typeof fetchPatientTrackingBilling>> | null>(null);
  const [patientDiagnostics, setPatientDiagnostics] = useState<Awaited<ReturnType<typeof fetchPatientTrackingDiagnostics>> | null>(null);

  const loadTracking = useCallback(async (token: string) => {
    try {
      const view = await fetchMyTracking(token);
      setTracking(view);
      setErrorMsg(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not refresh tracking.");
    }
  }, []);

  // Auto-exchange pending credential from receipt or restore existing session
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const pendingRaw = window.sessionStorage.getItem(PENDING_EXCHANGE_KEY);
      if (pendingRaw) {
        window.sessionStorage.removeItem(PENDING_EXCHANGE_KEY);
        const parsed = JSON.parse(pendingRaw) as {
          trackingReference?: string;
          trackingSecret?: string;
        };
        if (parsed.trackingReference && parsed.trackingSecret) {
          void Promise.resolve().then(async () => {
            setLoading(true);
            try {
              const res = await exchangeTrackingCredential({
                trackingReference: parsed.trackingReference!,
                trackingSecret: parsed.trackingSecret!,
              });
              window.sessionStorage.setItem(TRACKING_SESSION_KEY, res.session_token);
              setSessionToken(res.session_token);
              setTracking(res.tracking);
            } catch (err) {
              setErrorMsg(err instanceof Error ? err.message : "Could not open tracking session.");
            } finally {
              setLoading(false);
            }
          });
          return;
        }
      }

      const existing = window.sessionStorage.getItem(TRACKING_SESSION_KEY);
      if (existing) {
        void Promise.resolve().then(() => {
          setSessionToken(existing);
          return loadTracking(existing);
        });
      }
    } catch {
      // Ignore storage errors
    }
  }, [loadTracking]);

  // Real-time WebSocket updates via fresh single-use ticket on every connect/reconnect + stable dependencies
  const trackingDoctorId = tracking?.doctor_id ?? null;
  useEffect(() => {
    if (!sessionToken || !trackingDoctorId) return;
    const disconnect = connectQueueWebSocket(
      () => {
        void loadTracking(sessionToken);
      },
      {
        doctorId: trackingDoctorId,
        getWsTicket: () => fetchTrackingWsTicket(sessionToken),
        onStatusChange: setWsStatus,
      },
    );

    const poll = setInterval(() => {
      void loadTracking(sessionToken);
    }, 15000);

    return () => {
      disconnect();
      clearInterval(poll);
    };
  }, [sessionToken, trackingDoctorId, loadTracking]);

  const handleExchange = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);
    setLoading(true);
    try {
      const res = await exchangeTrackingCredential({
        trackingReference: trackingRef,
        trackingSecret,
      });
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(TRACKING_SESSION_KEY, res.session_token);
      }
      setSessionToken(res.session_token);
      setTracking(res.tracking);
      setTrackingSecret("");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not verify tracking credentials.");
    } finally {
      setLoading(false);
    }
  };

  const handleRecover = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction("recover");
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const msg = await recoverTrackingAccess(recoverEmail);
      setInfoMsg(msg);
      setRecoverSent(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not process recovery.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerifyRecovery = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyAction("recover-verify");
    setErrorMsg(null);
    try {
      const res = await verifyTrackingRecovery({ email: recoverEmail, code: recoverCode });
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(TRACKING_SESSION_KEY, res.session_token);
      }
      setSessionToken(res.session_token);
      setTracking(res.tracking);
      setRecoverSent(false);
      setRecoverCode("");
      setShowRecover(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not verify recovery code.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSignOut = async () => {
    if (sessionToken) {
      await clearTrackingSession(sessionToken);
    }
    if (typeof window !== "undefined") {
      window.sessionStorage.removeItem(TRACKING_SESSION_KEY);
      window.sessionStorage.removeItem(PENDING_EXCHANGE_KEY);
    }
    setSessionToken(null);
    setTracking(null);
    setConfirmCancel(false);
    setShowReschedule(false);
    setInfoMsg(null);
  };

  const handleCheckIn = async () => {
    if (!sessionToken) return;
    setBusyAction("checkin");
    setErrorMsg(null);
    try {
      const updated = await selfCheckInTracking(sessionToken);
      setTracking(updated);
      setInfoMsg("You are checked in and added to the doctor's active queue.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not check in.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleOpenReschedule = async () => {
    if (!sessionToken) return;
    setBusyAction("slots");
    setErrorMsg(null);
    try {
      const available = await fetchTrackingSlots(sessionToken);
      setSlots(available);
      setSelectedSlotId(available[0]?.slot_id ?? "");
      setShowReschedule(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load available slots.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleConfirmReschedule = async () => {
    if (!sessionToken || !selectedSlotId) return;
    setBusyAction("reschedule");
    setErrorMsg(null);
    try {
      const updated = await rescheduleViaTracking(sessionToken, selectedSlotId);
      setTracking(updated);
      setShowReschedule(false);
      setInfoMsg("Your appointment has been rescheduled.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not reschedule appointment.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancel = async () => {
    if (!sessionToken) return;
    setBusyAction("cancel");
    setErrorMsg(null);
    try {
      const updated = await cancelViaTracking(sessionToken);
      setTracking(updated);
      setConfirmCancel(false);
      setInfoMsg("Your appointment has been cancelled.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not cancel appointment.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleEnrollEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sessionToken) return;
    setBusyAction("email");
    setErrorMsg(null);
    try {
      const updated = await enrollTrackingEmail(sessionToken, {
        email: emailInput,
        consentEnabled: true,
        locale: language,
      });
      setTracking(updated);
      setEditingEmail(false);
      setInfoMsg("Verification code sent to your email.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not save email.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerifyOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sessionToken) return;
    setBusyAction("otp");
    setErrorMsg(null);
    try {
      const updated = await verifyTrackingEmailOtp(sessionToken, otpInput);
      setTracking(updated);
      setOtpInput("");
      setInfoMsg("Email verified! Near-turn alerts are active.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Verification code failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleToggleConsent = async () => {
    if (!sessionToken || !tracking) return;
    setBusyAction("consent");
    setErrorMsg(null);
    try {
      const updated = await updateTrackingConsent(sessionToken, !tracking.notifications.consent_enabled);
      setTracking(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not update preference.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleTogglePharmacyConsent = async () => {
    if (!sessionToken || !tracking?.pharmacy) return;
    setBusyAction("pharmacy-consent");
    setErrorMsg(null);
    try {
      const updated = await updatePharmacyNotificationConsent(
        sessionToken,
        !tracking.pharmacy.medicine_ready_notify_consent,
      );
      setTracking(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not update pharmacy alert preference.");
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <main className="sv-track min-h-screen bg-[#f8fafc] px-4 py-8 sm:py-12">
      <div className="mx-auto max-w-xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Link href="/" className="text-sm font-semibold text-[#0e5888] hover:underline">
            ← {copy.back}
          </Link>
          <div className="flex items-center gap-2">
            {(["en-IN", "hi-IN", "gu-IN"] as VoiceLanguage[]).map((loc) => (
              <button
                key={loc}
                type="button"
                onClick={() => setLanguage(loc)}
                className={`rounded-lg px-2.5 py-1 text-xs font-semibold border transition ${
                  language === loc
                    ? "bg-[#0e5888] text-white border-[#0e5888]"
                    : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                }`}
              >
                {loc === "en-IN" ? "EN" : loc === "hi-IN" ? "हिं" : "ગુ"}
              </button>
            ))}
            {tracking && (
              <button
                type="button"
                onClick={() => void handleSignOut()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                <LogOut className="h-3.5 w-3.5" />
                {copy.signOut}
              </button>
            )}
          </div>
        </div>

        {errorMsg && (
          <div role="alert" className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-800">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}
        {infoMsg && (
          <div role="status" className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{infoMsg}</span>
          </div>
        )}

        {!tracking ? (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-8 shadow-sm space-y-5">
            <div className="space-y-1">
              <p className="text-xs font-bold uppercase tracking-wider text-[#0e5888]">SayVia</p>
              <h1 className="text-2xl font-bold text-slate-900">{copy.title}</h1>
              <p className="text-sm text-slate-600">{copy.subtitle}</p>
            </div>

            <form onSubmit={handleExchange} className="space-y-4">
              <div>
                <label htmlFor="track-ref" className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                  {copy.refLabel}
                </label>
                <input
                  id="track-ref"
                  type="text"
                  required
                  value={trackingRef}
                  onChange={(e) => setTrackingRef(e.target.value)}
                  placeholder="SV-2026-K7M9Q2"
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-mono uppercase focus:border-[#0e5888] focus:outline-none"
                />
              </div>
              <div>
                <label htmlFor="track-secret" className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                  {copy.secretLabel}
                </label>
                <input
                  id="track-secret"
                  type="password"
                  required
                  value={trackingSecret}
                  onChange={(e) => setTrackingSecret(e.target.value)}
                  placeholder="••••••••••••••••"
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-mono focus:border-[#0e5888] focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={loading}
                className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-[#0e5888] px-4 py-3 text-sm font-semibold text-white hover:bg-[#0b476e] disabled:opacity-60"
              >
                <ShieldCheck className="h-4 w-4" />
                {loading ? copy.opening : copy.openBtn}
              </button>
            </form>

            <div className="border-t border-slate-100 pt-4">
              <button
                type="button"
                onClick={() => setShowRecover((v) => !v)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0e5888] hover:underline"
              >
                <KeyRound className="h-3.5 w-3.5" />
                {copy.lostTitle}
              </button>
              {showRecover && (
                <div className="mt-3 space-y-2.5">
                  <form onSubmit={handleRecover} className="flex gap-2">
                    <input
                      type="email"
                      required
                      value={recoverEmail}
                      onChange={(e) => setRecoverEmail(e.target.value)}
                      placeholder={copy.lostPlaceholder}
                      className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-[#0e5888] focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={busyAction === "recover"}
                      className="rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
                    >
                      {copy.recoverBtn}
                    </button>
                  </form>
                  {recoverSent && (
                    <form onSubmit={handleVerifyRecovery} className="flex gap-2">
                      <input
                        type="text"
                        required
                        value={recoverCode}
                        onChange={(e) => setRecoverCode(e.target.value)}
                        placeholder={copy.otpPlaceholder}
                        className="w-36 rounded-xl border border-slate-300 px-3 py-2 text-sm font-mono focus:border-[#0e5888] focus:outline-none"
                      />
                      <button
                        type="submit"
                        disabled={busyAction === "recover-verify"}
                        className="rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                      >
                        {copy.verifyOtp}
                      </button>
                    </form>
                  )}
                </div>
              )}
            </div>
          </section>
        ) : (
          <div className="space-y-5">
            {tracking.token_number && (
              <QueueTicket
                tokenNumber={tracking.token_number}
                status={tracking.queue_status ?? tracking.appointment_status}
                patientsAhead={tracking.queue_status === "scheduled" ? null : (tracking.patients_ahead ?? null)}
                currentlyServing={tracking.current_serving_token}
                doctorName={tracking.doctor_name}
                departmentName={tracking.department_name}
                connectionStatus={wsStatus === "connected" ? "connected" : wsStatus === "reconnecting" ? "reconnecting" : "disconnected"}
              />
            )}
            <section className="rounded-2xl border border-slate-200 bg-white p-6 sm:p-8 shadow-sm text-center space-y-5">
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span className="font-semibold text-[#0e5888]">{tracking.hospital_name}</span>
                <span className="font-mono">{tracking.tracking_reference}</span>
              </div>

              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{copy.yourToken}</p>
                <div className="mt-1 text-5xl font-extrabold tracking-tight text-[#0e5888]">
                  {tracking.token_number ?? "—"}
                </div>
                <p className="mt-1.5 text-sm font-medium text-slate-700">
                  {tracking.doctor_name} · {tracking.department_name}
                </p>
              </div>

              {tracking.queue_paused ? (
                <div className="inline-flex items-center gap-2 rounded-full bg-amber-100 px-4 py-1.5 text-sm font-semibold text-amber-900">
                  <PauseCircle className="h-4 w-4" />
                  {copy.paused} {tracking.pause_reason ? `(${tracking.pause_reason})` : ""}
                </div>
              ) : (
                <div className="grid grid-cols-3 gap-3 rounded-xl bg-slate-50 p-4 border border-slate-100">
                  <div>
                    <p className="text-[11px] font-semibold uppercase text-slate-500">{copy.aheadSuffix}</p>
                    <p className="mt-1 text-lg font-bold text-slate-900">
                      {tracking.queue_status === "scheduled" ? "—" : tracking.patients_ahead}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase text-slate-500">{copy.estWait}</p>
                    <p className="mt-1 text-base font-bold text-slate-900">{tracking.estimated_wait_range}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase text-slate-500">{copy.nowServing}</p>
                    <p className="mt-1 text-lg font-bold text-[#0e5888]">
                      {tracking.current_serving_token ?? "—"}
                    </p>
                  </div>
                </div>
              )}

              {tracking.delay_minutes > 0 && (
                <p className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-700">
                  <Clock className="h-3.5 w-3.5" />
                  +{tracking.delay_minutes} {copy.delayed}
                </p>
              )}

              {wsStatus !== "connected" && (
                <p className="text-xs text-amber-700 bg-amber-50 rounded-lg px-3 py-1.5">
                  {copy.staleHint}
                </p>
              )}

              <div className="flex items-center justify-between text-xs text-slate-500 pt-1">
                <span>
                  {wsStatus === "connected"
                    ? copy.liveLabel
                    : wsStatus === "reconnecting"
                      ? copy.reconnectingLabel
                      : copy.pollingLabel}
                </span>
                <button
                  type="button"
                  onClick={() => sessionToken && void loadTracking(sessionToken)}
                  className="inline-flex items-center gap-1 font-semibold text-[#0e5888] hover:underline"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  {copy.refresh}
                </button>
              </div>

              <div className="space-y-2 pt-2">
                <div className="flex flex-wrap gap-2.5 justify-center">
                  {tracking.queue_status === "scheduled" && (
                    <button
                      type="button"
                      disabled={busyAction === "checkin" || tracking.check_in_available === false}
                      onClick={() => void handleCheckIn()}
                      className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {tracking.check_in_available === false ? copy.checkInUnavailable : copy.checkInNow}
                    </button>
                  )}
                  {["scheduled", "confirmed"].includes(tracking.appointment_status) && (
                    <button
                      type="button"
                      disabled={busyAction === "slots"}
                      onClick={() => void handleOpenReschedule()}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <CalendarClock className="h-4 w-4" />
                      {copy.reschedule}
                    </button>
                  )}
                  {["scheduled", "confirmed"].includes(tracking.appointment_status) && !confirmCancel && (
                    <button
                      type="button"
                      onClick={() => setConfirmCancel(true)}
                      className="rounded-xl border border-rose-200 px-4 py-2 text-sm font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      {copy.cancelAppt}
                    </button>
                  )}
                </div>
                {tracking.queue_status === "scheduled" && tracking.check_in_available === false && tracking.check_in_unavailable_reason && (
                  <p className="text-xs text-slate-500">{tracking.check_in_unavailable_reason}</p>
                )}
              </div>

              {confirmCancel && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm space-y-2">
                  <p className="font-semibold text-rose-900">{copy.cancelAppt}?</p>
                  <div className="flex justify-center gap-2">
                    <button
                      type="button"
                      disabled={busyAction === "cancel"}
                      onClick={() => void handleCancel()}
                      className="rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                    >
                      {copy.confirmCancel}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmCancel(false)}
                      className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700"
                    >
                      {copy.keepAppt}
                    </button>
                  </div>
                </div>
              )}

              {showReschedule && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-left space-y-3">
                  <p className="text-xs font-bold uppercase text-slate-600">{copy.reschedule}</p>
                  {slots.length === 0 ? (
                    <p className="text-xs text-slate-500">No replacement slots available right now.</p>
                  ) : (
                    <>
                      <select
                        value={selectedSlotId}
                        onChange={(e) => setSelectedSlotId(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                      >
                        {slots.map((s) => (
                          <option key={s.slot_id} value={s.slot_id}>
                            {new Date(s.starts_at).toLocaleString()} — {s.doctor_name}
                          </option>
                        ))}
                      </select>
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={busyAction === "reschedule"}
                          onClick={() => void handleConfirmReschedule()}
                          className="rounded-lg bg-[#0e5888] px-3.5 py-1.5 text-xs font-semibold text-white"
                        >
                          {copy.reschedule}
                        </button>
                        <button
                          type="button"
                          onClick={() => setShowReschedule(false)}
                          className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700"
                        >
                          {copy.keepAppt}
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}
            </section>

            {/* Progress Timeline */}
            <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-sm font-bold text-slate-900 mb-4">{copy.timeline}</h2>
              <ol className="space-y-3">
                {tracking.timeline.map((step) => (
                  <li key={step.step} className="flex items-center gap-3 text-sm">
                    <span
                      className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                        step.completed
                          ? "bg-emerald-100 text-emerald-700"
                          : step.current
                            ? "bg-[#0e5888] text-white"
                            : "bg-slate-100 text-slate-400"
                      }`}
                    >
                      {step.completed ? "✓" : step.current ? "●" : "○"}
                    </span>
                    <span className={step.completed || step.current ? "font-semibold text-slate-900" : "text-slate-500"}>
                      {step.label}
                    </span>
                  </li>
                ))}
              </ol>
            </section>

            {/* Pharmacy Pickup Status */}
            {tracking.pharmacy && (
              <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Pill className="h-4 w-4 text-[#0e5888]" />
                    <h2 className="text-sm font-bold text-slate-900">Hospital Pharmacy Pickup</h2>
                  </div>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold capitalize text-slate-800">
                    {tracking.pharmacy.fulfillment_status.replaceAll("_", " ")}
                  </span>
                </div>
                <p className="text-xs text-slate-600">
                  Order Reference:{" "}
                  <span className="font-mono font-semibold text-slate-900">
                    {tracking.pharmacy.pharmacy_reference}
                  </span>
                </p>
                {tracking.notifications.email_verified && (
                  <div className="flex items-center justify-between gap-2 pt-1 border-t border-slate-100">
                    <span className="text-xs text-slate-600">
                      Medicine-ready email alert:{" "}
                      <strong>
                        {tracking.pharmacy.medicine_ready_notify_consent ? "Enabled" : "Disabled"}
                      </strong>
                    </span>
                    <button
                      type="button"
                      disabled={busyAction === "pharmacy-consent"}
                      onClick={() => void handleTogglePharmacyConsent()}
                      className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      {tracking.pharmacy.medicine_ready_notify_consent ? "Disable Alert" : "Enable Alert"}
                    </button>
                  </div>
                )}
              </section>
            )}

            {/* Optional Email Notifications */}
            <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Mail className="h-4 w-4 text-[#0e5888]" />
                  <h2 className="text-sm font-bold text-slate-900">{copy.alertsTitle}</h2>
                </div>
                {tracking.notifications.email_verified && (
                  <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                    {copy.alertsVerified}
                  </span>
                )}
              </div>

              {!tracking.notifications.has_email || editingEmail ? (
                <form onSubmit={handleEnrollEmail} className="space-y-3">
                  <p className="text-xs text-slate-600">{copy.alertsSub}</p>
                  <div className="flex gap-2">
                    <input
                      type="email"
                      required
                      value={emailInput}
                      onChange={(e) => setEmailInput(e.target.value)}
                      placeholder="name@example.com"
                      className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-[#0e5888] focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={busyAction === "email"}
                      className="rounded-xl bg-[#0e5888] px-4 py-2 text-sm font-semibold text-white hover:bg-[#0b476e]"
                    >
                      {copy.saveOtp}
                    </button>
                  </div>
                </form>
              ) : !tracking.notifications.email_verified ? (
                <form onSubmit={handleVerifyOtp} className="space-y-3">
                  <p className="text-xs text-slate-600">
                    Enter the 6-digit code sent to <strong>{tracking.notifications.masked_email}</strong>.
                  </p>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      required
                      value={otpInput}
                      onChange={(e) => setOtpInput(e.target.value)}
                      placeholder={copy.otpPlaceholder}
                      className="w-36 rounded-xl border border-slate-300 px-3 py-2 text-sm font-mono focus:border-[#0e5888] focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={busyAction === "otp"}
                      className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
                    >
                      {copy.verifyOtp}
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingEmail(true)}
                      className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700"
                    >
                      {copy.changeEmail}
                    </button>
                  </div>
                </form>
              ) : (
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs text-slate-600">
                    <strong>{tracking.notifications.masked_email}</strong> —{" "}
                    {tracking.notifications.consent_enabled ? copy.alertsEnabled : copy.alertsDisabled}
                  </p>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingEmail(true)}
                      className="rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700"
                    >
                      {copy.changeEmail}
                    </button>
                    <button
                      type="button"
                      disabled={busyAction === "consent"}
                      onClick={() => void handleToggleConsent()}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      {tracking.notifications.consent_enabled ? (
                        <>
                          <BellOff className="h-3.5 w-3.5" /> Disable
                        </>
                      ) : (
                        <>
                          <Bell className="h-3.5 w-3.5" /> Enable
                        </>
                      )}
                    </button>
                  </div>
                </div>
              )}
            </section>

            {sessionToken && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-bold text-slate-900">Hospital Billing &amp; Invoices</h2>
                  <button
                    type="button"
                    onClick={() => {
                      void fetchPatientTrackingBilling(sessionToken).then(setPatientBilling).catch(() => {});
                    }}
                    className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Load My Bill
                  </button>
                </div>
                {patientBilling && (
                  <div className="space-y-2 text-xs">
                    {patientBilling.invoices.length === 0 ? (
                      <p className="text-slate-500">
                        {patientBilling.charges.length > 0
                          ? `${patientBilling.charges.length} charge(s) recorded; invoice pending.`
                          : "No hospital charges recorded yet."}
                      </p>
                    ) : (
                      patientBilling.invoices.map((inv) => (
                        <div key={inv.invoice_id} className="rounded-xl border border-slate-100 bg-slate-50 p-3 flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <strong className="font-mono">{inv.invoice_number}</strong> · <span className="uppercase">{inv.status}</span>
                            <div className="text-slate-600">
                              Net: {inv.currency} {inv.net_amount} · Paid: {inv.currency} {inv.paid_amount} · Remaining: {inv.currency} {inv.outstanding_amount}
                            </div>
                          </div>
                          <div className="flex flex-wrap gap-2">
                            <a
                              href={`/api/v1/billing/patient/invoices/${inv.invoice_id}/pdf?tracking_session=${encodeURIComponent(sessionToken)}`}
                              target="_blank"
                              rel="noreferrer"
                              className="rounded-lg bg-[#0e5888] px-3 py-1.5 font-semibold text-white"
                            >
                              Invoice PDF
                            </a>
                          </div>
                        </div>
                      ))
                    )}
                    {patientBilling.payments.length > 0 && (
                      <div className="space-y-1.5 pt-2">
                        <div className="font-semibold text-slate-700">Payments &amp; Receipts</div>
                        {patientBilling.payments.map((p) => (
                          <div key={p.payment_id} className="flex items-center justify-between rounded-lg border border-slate-100 bg-white px-3 py-2">
                            <span>
                              <strong className="font-mono">{p.payment_reference}</strong> · {p.payment_method.toUpperCase()} · INR {p.amount} · <span className="uppercase">{p.status}</span>
                            </span>
                            {p.status === "confirmed" && (
                              <a
                                href={`/api/v1/billing/patient/payments/${p.payment_id}/receipt-pdf?tracking_session=${encodeURIComponent(sessionToken)}`}
                                target="_blank"
                                rel="noreferrer"
                                className="rounded bg-emerald-700 px-2.5 py-1 font-semibold text-white"
                              >
                                Receipt PDF
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                    {patientBilling.refunds && patientBilling.refunds.length > 0 && (
                      <div className="space-y-1 pt-2">
                        <div className="font-semibold text-slate-700">Refunds</div>
                        {patientBilling.refunds.map((r) => (
                          <div key={r.refund_id} className="rounded-lg border border-amber-100 bg-amber-50 px-3 py-1.5">
                            <strong className="font-mono">{r.refund_reference}</strong> · INR {r.amount} · <span className="uppercase">{r.status}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </section>
            )}

            {sessionToken && (
              <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-base font-bold text-slate-900">Diagnostics &amp; Laboratory Reports</h2>
                    <p className="text-xs text-slate-500">Appointment-scoped diagnostic orders, status &amp; verified PDF reports</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      void fetchPatientTrackingDiagnostics(sessionToken).then(setPatientDiagnostics).catch(() => {});
                    }}
                    className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Load My Reports
                  </button>
                </div>
                {patientDiagnostics && (
                  <div className="space-y-2 text-xs">
                    {patientDiagnostics.orders.length === 0 ? (
                      <div className="text-slate-500">No diagnostic orders for this appointment.</div>
                    ) : (
                      patientDiagnostics.orders.map((ord) => (
                        <div key={ord.order_id} className="rounded-xl border border-slate-200 p-3 space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <strong className="font-mono text-[#0E5888]">{ord.order_reference}</strong>
                            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold uppercase">{ord.status.replace("_", " ")}</span>
                          </div>
                          <div className="text-slate-600">{ord.services.map((s) => `${s.service_name} (${s.status})`).join(" · ")}</div>
                          {ord.report && (
                            <div className="pt-1 flex flex-wrap items-center justify-between gap-2">
                              <span className="text-emerald-700 font-semibold">
                                Verified Report {ord.report.report_reference} · v{ord.report.current_version} ({ord.report.status})
                              </span>
                              <a
                                href={`/api/v1/laboratory/patient/reports/${ord.report.report_id}/pdf?tracking_session=${encodeURIComponent(sessionToken)}`}
                                target="_blank"
                                rel="noreferrer"
                                className="rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white"
                              >
                                Download Report PDF
                              </a>
                            </div>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                )}
              </section>
            )}

            {sessionToken && (
              <SayviaCopilotPanel
                roleContext="patient"
                trackingSessionToken={sessionToken}
                compact
                title="SAYVIA Visit Assistant"
                subtitle="Ask about your queue token, lab report, pharmacy order, or bill balance"
              />
            )}
          </div>
        )}
      </div>
    </main>
  );
}

export default function TrackPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-[#f8fafc] p-8 text-center text-sm text-slate-500">Loading tracker…</div>}>
      <TrackPageInner />
    </Suspense>
  );
}
