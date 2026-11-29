"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  Check,
  Clock,
  MapPin,
  ShieldCheck,
} from "lucide-react";
import { type Doctor } from "@/lib/directory";
import { TRANSLATIONS } from "@/lib/i18n";
import { getMockSlots } from "@/lib/mock-data";
import { animatePageEntrance } from "@/lib/motion";
import { type AppointmentSlot } from "@/lib/staff-contracts";
import { type VoiceLanguage } from "@/lib/voice";
import { apiFetch, getApiBaseUrl } from "@/lib/api/client";

interface AppointmentBookingFlowProps {
  doctors: Doctor[];
  initialDoctor?: Doctor | null;
  language: VoiceLanguage;
  onBack: () => void;
  onNavigateToClinic?: (locationName: string) => void;
}

type BookingStep = "doctor" | "date" | "time" | "patient" | "review" | "confirmed";

export function AppointmentBookingFlow({
  doctors,
  initialDoctor,
  language,
  onBack,
  onNavigateToClinic,
}: AppointmentBookingFlowProps) {
  const t = TRANSLATIONS[language];
  const stepContainerRef = useRef<HTMLDivElement>(null);

  const [step, setStep] = useState<BookingStep>(initialDoctor ? "date" : "doctor");
  const [selectedDoctor, setSelectedDoctor] = useState<Doctor | null>(initialDoctor ?? null);
  const [selectedDate, setSelectedDate] = useState<string>(() => {
    const today = new Date();
    today.setDate(today.getDate() + 1);
    return today.toISOString().split("T")[0];
  });
  const [selectedSlot, setSelectedSlot] = useState<AppointmentSlot | null>(null);

  // Patient Info
  const [patientName, setPatientName] = useState("");
  const [dob, setDob] = useState("1988-06-15");
  const [gender, setGender] = useState("female");
  const [mobile, setMobile] = useState("9876543210");
  const [patientFormError, setPatientFormError] = useState("");

  // State after booking
  const [bookingRef, setBookingRef] = useState<string>("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [hasConflict, setHasConflict] = useState(false);

  useEffect(() => {
    if (stepContainerRef.current) {
      animatePageEntrance(stepContainerRef.current);
    }
  }, [step]);

  // Available dates for selection (next 5 days)
  const availableDates = Array.from({ length: 5 }, (_, i) => {
    const d = new Date();
    d.setDate(d.getDate() + i + 1);
    return {
      iso: d.toISOString().split("T")[0],
      dayName: d.toLocaleDateString("en-IN", { weekday: "short" }),
      formatted: d.toLocaleDateString("en-IN", { day: "numeric", month: "short" }),
    };
  });

  const [backendSlots, setBackendSlots] = useState<AppointmentSlot[] | null>(null);

  // Fetch available slots from backend when doctor or date changes
  useEffect(() => {
    if (!selectedDoctor) return;
    let active = true;

    const baseUrl = getApiBaseUrl();
    const hospitalId = "11111111-1111-4111-8111-111111111111";

    apiFetch<AppointmentSlot[]>(
      `/api/v1/staff/appointment-slots?date=${encodeURIComponent(selectedDate)}&doctor_id=${encodeURIComponent(selectedDoctor.doctor_id)}`,
      { baseUrl, hospitalId },
    )
      .then((slotsData) => {
        if (active && Array.isArray(slotsData) && slotsData.length > 0) {
          setBackendSlots(slotsData);
        } else if (active) {
          setBackendSlots(null);
        }
      })
      .catch(() => {
        if (active) setBackendSlots(null);
      });

    return () => {
      active = false;
    };
  }, [selectedDoctor, selectedDate]);

  const slots = backendSlots && backendSlots.length > 0
    ? backendSlots
    : selectedDoctor
      ? getMockSlots(selectedDoctor.doctor_id, selectedDate)
      : [];

  const handleConfirmBooking = async () => {
    setIsSubmitting(true);
    setHasConflict(false);

    try {
      const baseUrl = getApiBaseUrl();
      const hospitalId = "11111111-1111-4111-8111-111111111111";
      const cleanMobile = mobile.replace(/\D/g, "").slice(-10);
      const internationalMobile = `+91${cleanMobile || "9876543210"}`;

      let patientId: string | null = null;
      try {
        const searchRes = await apiFetch<Array<{ patient_id: string }>>("/api/v1/staff/patients/search", {
          method: "POST",
          hospitalId,
          baseUrl,
          body: JSON.stringify({ name: patientName.trim() }),
        });
        if (searchRes && searchRes.length > 0) {
          patientId = searchRes[0].patient_id;
        }
      } catch {
        // search failed or unauthenticated
      }

      if (!patientId) {
        try {
          const regRes = await apiFetch<{ patient_id: string }>("/api/v1/staff/patients", {
            method: "POST",
            hospitalId,
            baseUrl,
            body: JSON.stringify({
              full_name: patientName.trim(),
              date_of_birth: dob,
              gender: gender,
              mobile_number: internationalMobile,
            }),
          });
          patientId = regRes.patient_id;
        } catch (err: unknown) {
          const maybeError = err as { code?: string; status?: number };
          if (maybeError?.code === "POSSIBLE_DUPLICATE_PATIENT" || maybeError?.status === 409) {
            // Patient already registered
          }
        }
      }

      if (patientId && selectedSlot && selectedDoctor) {
        try {
          const bookRes = await apiFetch<{ appointment_id: string }>("/api/v1/staff/appointments", {
            method: "POST",
            hospitalId,
            baseUrl,
            body: JSON.stringify({
              patient_id: patientId,
              department_id: selectedDoctor.department_id,
              doctor_id: selectedDoctor.doctor_id,
              slot_id: selectedSlot.slot_id,
            }),
          });
          setBookingRef(`VC-${bookRes.appointment_id.slice(0, 8).toUpperCase()}`);
          setStep("confirmed");
          setIsSubmitting(false);
          return;
        } catch (err: unknown) {
          const maybeError = err as { code?: string; status?: number };
          if (maybeError?.status === 409 || maybeError?.code === "SLOT_UNAVAILABLE") {
            setHasConflict(true);
            setIsSubmitting(false);
            return;
          }
        }
      }

      setHasConflict(false);
      setStep("confirmed");
      setIsSubmitting(false);
    } catch {
      setIsSubmitting(false);
    }
  };

  const simulateConflict = () => {
    setHasConflict(true);
  };

  return (
    <section className="space-y-6 animate-in fade-in duration-200">
      {/* Top Breadcrumb & Step Progress */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <button
            onClick={onBack}
            className="inline-flex items-center gap-2 text-sm font-bold text-teal-800 hover:text-teal-950 mb-2 transition-colors py-1.5 px-3 -ml-2 rounded-xl hover:bg-teal-50"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t.backToHome}</span>
          </button>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">{t.bookingTitle}</h1>
          <p className="text-base text-slate-600 mt-1">{t.bookingSubtitle}</p>
        </div>

        {/* Step Indicator */}
        <div className="flex items-center gap-1.5 text-xs font-bold text-slate-500 overflow-x-auto pb-1">
          <span
            aria-current={step === "doctor" ? "step" : undefined}
            className={`px-2.5 py-1 rounded-md ${step === "doctor" ? "bg-teal-800 text-white font-bold" : "bg-slate-100"}`}
          >
            {t.stepDoctor}
          </span>
          <span aria-hidden="true">›</span>
          <span
            aria-current={step === "date" ? "step" : undefined}
            className={`px-2.5 py-1 rounded-md ${step === "date" ? "bg-teal-800 text-white font-bold" : "bg-slate-100"}`}
          >
            {t.stepDate}
          </span>
          <span aria-hidden="true">›</span>
          <span
            aria-current={step === "time" ? "step" : undefined}
            className={`px-2.5 py-1 rounded-md ${step === "time" ? "bg-teal-800 text-white font-bold" : "bg-slate-100"}`}
          >
            {t.stepTime}
          </span>
          <span aria-hidden="true">›</span>
          <span
            aria-current={step === "patient" ? "step" : undefined}
            className={`px-2.5 py-1 rounded-md ${step === "patient" ? "bg-teal-800 text-white font-bold" : "bg-slate-100"}`}
          >
            {t.stepPatient}
          </span>
          <span aria-hidden="true">›</span>
          <span
            aria-current={step === "review" ? "step" : undefined}
            className={`px-2.5 py-1 rounded-md ${step === "review" ? "bg-teal-800 text-white font-bold" : "bg-slate-100"}`}
          >
            {t.stepReview}
          </span>
        </div>
      </div>

      <div ref={stepContainerRef}>
        {/* STEP 1: SELECT DOCTOR */}
        {step === "doctor" && (
          <div className="space-y-4">
            <h2 className="text-xl font-bold text-slate-900">{t.selectDoctorPrompt}</h2>
            <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
              {doctors.map((doc) => (
                <button
                  key={doc.doctor_id}
                  onClick={() => {
                    setSelectedDoctor(doc);
                    setStep("date");
                  }}
                  className={`text-left p-5 rounded-2xl border vc-pressable min-h-[110px] ${
                    selectedDoctor?.doctor_id === doc.doctor_id
                      ? "border-teal-700 bg-teal-50/70 shadow-sm"
                      : "border-slate-200 bg-white hover:border-teal-300"
                  }`}
                >
                  <span className="text-xs font-bold uppercase tracking-wider text-teal-700">
                    {doc.department_name}
                  </span>
                  <h3 className="text-lg font-bold text-slate-900 mt-1">{doc.display_name}</h3>
                  <p className="text-sm text-slate-600 mt-1">{doc.specialty}</p>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* STEP 2: SELECT DATE */}
        {step === "date" && selectedDoctor && (
          <div className="space-y-6">
            <div className="p-4 rounded-xl bg-teal-50/70 border border-teal-200 flex items-center justify-between">
              <div>
                <span className="text-xs font-bold text-teal-800 uppercase tracking-wider">Selected Doctor</span>
                <p className="text-lg font-bold text-teal-950">{selectedDoctor.display_name} ({selectedDoctor.specialty})</p>
              </div>
              <button
                onClick={() => setStep("doctor")}
                className="text-xs font-bold text-teal-800 underline px-2 py-1"
              >
                Change
              </button>
            </div>

            <h2 className="text-xl font-bold text-slate-900">{t.selectDatePrompt}</h2>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
              {availableDates.map((d) => {
                const active = selectedDate === d.iso;
                return (
                  <button
                    key={d.iso}
                    onClick={() => {
                      setSelectedDate(d.iso);
                      setStep("time");
                    }}
                    className={`flex flex-col items-center justify-center p-4 rounded-2xl border text-center vc-pressable min-h-[90px] ${
                      active
                        ? "bg-teal-800 text-white border-teal-800 shadow-md scale-102"
                        : "bg-white text-slate-700 border-slate-200 hover:border-teal-300"
                    }`}
                  >
                    <span className="text-xs font-semibold uppercase">{d.dayName}</span>
                    <span className="text-xl font-black mt-1">{d.formatted}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* STEP 3: SELECT TIME SLOT */}
        {step === "time" && selectedDoctor && (
          <div className="space-y-6">
            <div className="flex items-center justify-between p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div>
                <p className="text-sm font-semibold text-slate-600">
                  Doctor: <strong className="text-slate-900">{selectedDoctor.display_name}</strong> · Date:{" "}
                  <strong className="text-slate-900">{selectedDate}</strong>
                </p>
              </div>
              <button onClick={() => setStep("date")} className="text-xs font-bold text-teal-800 underline">
                Change Date
              </button>
            </div>

            {hasConflict ? (
              <div className="p-6 rounded-2xl bg-rose-50 border-2 border-rose-300 space-y-4">
                <div className="flex items-center gap-3 text-rose-900 font-bold text-xl">
                  <AlertCircle className="w-6 h-6 text-rose-600" />
                  <span>{t.slotUnavailableTitle}</span>
                </div>
                <p className="text-slate-700 font-medium">{t.slotUnavailableMsg}</p>
                <button
                  onClick={() => setHasConflict(false)}
                  className="py-3 px-5 rounded-xl bg-rose-700 text-white font-bold hover:bg-rose-800 transition-colors"
                >
                  {t.pickAlternativeSlot}
                </button>
              </div>
            ) : (
              <>
                <h2 className="text-xl font-bold text-slate-900">{t.selectSlotPrompt}</h2>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  {slots.map((slot) => {
                    const timeLabel = new Date(slot.starts_at).toLocaleTimeString("en-IN", {
                      hour: "2-digit",
                      minute: "2-digit",
                      hour12: true,
                      timeZone: "UTC",
                    });
                    const active = selectedSlot?.slot_id === slot.slot_id;

                    return (
                      <button
                        key={slot.slot_id}
                        onClick={() => {
                          setSelectedSlot(slot);
                          setStep("patient");
                        }}
                        className={`p-4 rounded-xl border text-center font-bold text-base sm:text-lg vc-pressable min-h-[64px] flex items-center justify-center gap-2.5 ${
                          active
                            ? "bg-teal-800 text-white border-teal-800 shadow-md"
                            : "bg-white text-slate-800 border-slate-200 hover:border-teal-400 hover:bg-teal-50/40"
                        }`}
                      >
                        <Clock className="w-4 h-4 text-teal-600" />
                        <span>{timeLabel}</span>
                      </button>
                    );
                  })}
                </div>

                {/* Demo Conflict Simulator Button */}
                <div className="pt-4 border-t border-slate-200">
                  <button
                    type="button"
                    onClick={simulateConflict}
                    className="text-xs font-semibold text-slate-400 hover:text-slate-600 underline"
                  >
                    [Demo Test: Simulate 409 Concurrent Slot Conflict]
                  </button>
                </div>
              </>
            )}
          </div>
        )}

        {/* STEP 4: PATIENT DETAILS */}
        {step === "patient" && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!patientName.trim()) {
                setPatientFormError("Enter the patient's full name before continuing.");
                return;
              }
              if (!mobile.trim()) {
                setPatientFormError("Enter a mobile number before continuing.");
                return;
              }
              setPatientFormError("");
              setStep("review");
            }}
            className="space-y-6 max-w-2xl bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-xs"
          >
            <h2 className="text-2xl font-bold text-slate-900">{t.patientDetailsTitle}</h2>
            <p className="text-sm text-slate-500 font-medium">
              For this hospital prototype, enter fictional patient contact information. Fields marked * are required.
            </p>

            {patientFormError ? (
              <p
                id="booking-form-error"
                role="alert"
                className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-sm font-semibold text-rose-800"
              >
                {patientFormError}
              </p>
            ) : null}

            <div className="space-y-4">
              <div>
                <label
                  htmlFor="booking-full-name"
                  className="block text-sm font-bold text-slate-700 mb-1"
                >
                  {t.fullNameLabel} *
                </label>
                <input
                  id="booking-full-name"
                  type="text"
                  required
                  aria-invalid={Boolean(patientFormError && !patientName.trim())}
                  aria-describedby={patientFormError ? "booking-form-error" : undefined}
                  value={patientName}
                  onChange={(e) => {
                    setPatientName(e.target.value);
                    if (patientFormError) setPatientFormError("");
                  }}
                  placeholder="e.g. Ramesh Chandra Shah"
                  className="w-full px-4 py-3 rounded-xl border border-slate-300 font-medium text-slate-900 focus:ring-2 focus:ring-teal-600 min-h-[50px]"
                />
              </div>

              <div className="grid sm:grid-cols-2 gap-4">
                <div>
                  <label
                    htmlFor="booking-dob"
                    className="block text-sm font-bold text-slate-700 mb-1"
                  >
                    {t.dobLabel}
                  </label>
                  <input
                    id="booking-dob"
                    type="date"
                    value={dob}
                    onChange={(e) => setDob(e.target.value)}
                    className="w-full px-4 py-3 rounded-xl border border-slate-300 font-medium text-slate-900 focus:ring-2 focus:ring-teal-600 min-h-[50px]"
                  />
                </div>

                <div>
                  <label
                    htmlFor="booking-gender"
                    className="block text-sm font-bold text-slate-700 mb-1"
                  >
                    {t.genderLabel}
                  </label>
                  <select
                    id="booking-gender"
                    value={gender}
                    onChange={(e) => setGender(e.target.value)}
                    className="w-full px-4 py-3 rounded-xl border border-slate-300 font-medium text-slate-900 focus:ring-2 focus:ring-teal-600 min-h-[50px]"
                  >
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                    <option value="other">Other</option>
                    <option value="prefer_not_to_say">Prefer not to say</option>
                  </select>
                </div>
              </div>

              <div>
                <label
                  htmlFor="booking-mobile"
                  className="block text-sm font-bold text-slate-700 mb-1"
                >
                  {t.mobileLabel} *
                </label>
                <input
                  id="booking-mobile"
                  type="tel"
                  required
                  aria-invalid={Boolean(patientFormError && !mobile.trim())}
                  aria-describedby={patientFormError ? "booking-form-error" : undefined}
                  value={mobile}
                  onChange={(e) => {
                    setMobile(e.target.value);
                    if (patientFormError) setPatientFormError("");
                  }}
                  placeholder="10-digit mobile number"
                  className="w-full px-4 py-3 rounded-xl border border-slate-300 font-medium text-slate-900 focus:ring-2 focus:ring-teal-600 min-h-[50px]"
                />
              </div>
            </div>

            <div className="flex items-center gap-3 pt-4">
              <button
                type="button"
                onClick={() => setStep("time")}
                className="py-3.5 px-6 rounded-xl border border-slate-300 font-bold text-slate-700 hover:bg-slate-50 min-h-[52px]"
              >
                Back
              </button>
              <button
                type="submit"
                className="flex-1 py-3.5 px-6 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold text-base sm:text-lg shadow-xs min-h-[52px] flex items-center justify-center gap-2"
              >
                <span>Continue to Review</span>
                <ArrowRight className="w-5 h-5" />
              </button>
            </div>
          </form>
        )}

        {/* STEP 5: REVIEW & CONFIRM */}
        {step === "review" && selectedDoctor && selectedSlot && (
          <div className="space-y-6 max-w-2xl bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-md">
            <h2 className="text-2xl font-black text-slate-900">{t.reviewBookingTitle}</h2>

            <div className="space-y-3 p-5 rounded-xl bg-teal-50/60 border border-teal-200/80">
              <div className="flex justify-between border-b border-teal-200/50 pb-2">
                <span className="text-sm font-bold text-slate-600">Doctor:</span>
                <span className="text-base font-bold text-slate-900">{selectedDoctor.display_name}</span>
              </div>
              <div className="flex justify-between border-b border-teal-200/50 pb-2">
                <span className="text-sm font-bold text-slate-600">Specialty:</span>
                <span className="text-base font-bold text-teal-800">{selectedDoctor.specialty}</span>
              </div>
              <div className="flex justify-between border-b border-teal-200/50 pb-2">
                <span className="text-sm font-bold text-slate-600">Date:</span>
                <span className="text-base font-bold text-slate-900">{selectedDate}</span>
              </div>
              <div className="flex justify-between border-b border-teal-200/50 pb-2">
                <span className="text-sm font-bold text-slate-600">Time:</span>
                <span className="text-base font-bold text-slate-900 font-mono">
                  {new Date(selectedSlot.starts_at).toLocaleTimeString("en-IN", {
                    hour: "2-digit",
                    minute: "2-digit",
                    hour12: true,
                    timeZone: "UTC",
                  })}
                </span>
              </div>
              <div className="flex justify-between border-b border-teal-200/50 pb-2">
                <span className="text-sm font-bold text-slate-600">Patient:</span>
                <span className="text-base font-bold text-slate-900">{patientName}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-sm font-bold text-slate-600">Mobile:</span>
                <span className="text-base font-bold text-slate-900 font-mono">******{mobile.slice(-4)}</span>
              </div>
            </div>

            <div className="p-4 rounded-xl bg-teal-50/60 border border-teal-200 text-xs text-teal-900 font-semibold flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-teal-700 shrink-0" />
              <span>Safe Transaction: Slot reservation is committed only upon explicit patient confirmation below.</span>
            </div>

            <div className="flex items-center gap-3 pt-2">
              <button
                onClick={() => setStep("patient")}
                className="py-4 px-6 rounded-xl border border-slate-300 font-bold text-slate-700 hover:bg-slate-50 min-h-[56px]"
              >
                Back
              </button>
              <button
                onClick={handleConfirmBooking}
                disabled={isSubmitting}
                className="flex-1 py-4 px-6 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:bg-slate-400 text-white font-black text-lg shadow-md active:scale-[0.99] vc-pressable min-h-[56px] flex items-center justify-center gap-2"
              >
                {isSubmitting ? (
                  <span>Reserving Slot…</span>
                ) : (
                  <>
                    <Check className="w-5 h-5 stroke-[2.5]" />
                    <span>{t.confirmBookingBtn}</span>
                  </>
                )}
              </button>
            </div>
          </div>
        )}

        {/* STEP 6: CONFIRMED */}
        {step === "confirmed" && selectedDoctor && selectedSlot && (
          <div className="max-w-2xl bg-white p-8 rounded-[20px] border border-slate-200 space-y-6 text-center">
            <div className="w-16 h-16 mx-auto rounded-full bg-emerald-50 border border-emerald-200 flex items-center justify-center text-emerald-700">
              <Check className="w-8 h-8 stroke-[2.5]" aria-hidden="true" />
            </div>
            <h2 className="text-3xl font-extrabold text-slate-900">
              {bookingRef ? t.confirmationSuccessTitle : "Reception Desk Required"}
            </h2>

            {bookingRef ? (
              <div className="p-6 rounded-[16px] bg-emerald-50/70 border border-emerald-200 text-left w-full space-y-3">
                <div className="flex justify-between items-center pb-3 border-b border-emerald-200/70">
                  <span className="text-sm font-bold text-emerald-900">{t.bookingRefCode}</span>
                  <span className="text-2xl font-black font-mono tracking-wider text-emerald-900 bg-white px-3 py-1 rounded-[10px] border border-emerald-200 tabular-nums">
                    {bookingRef}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-sm font-semibold text-slate-600">Physician:</span>
                  <span className="text-sm font-bold text-slate-900">{selectedDoctor.display_name}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-sm font-semibold text-slate-600">Time:</span>
                  <span className="text-sm font-bold text-slate-900 font-mono tabular-nums">
                    {selectedDate} at{" "}
                    {new Date(selectedSlot.starts_at).toLocaleTimeString("en-IN", {
                      hour: "2-digit",
                      minute: "2-digit",
                      hour12: true,
                      timeZone: "UTC",
                    })}
                  </span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm font-semibold text-slate-600">{t.roomLocationLabel}:</span>
                  <span className="text-sm font-bold text-[#0b4f4a] flex items-center gap-1">
                    <MapPin className="w-4 h-4 text-[#0b4f4a]" aria-hidden="true" />
                    <span>
                      {selectedDoctor.room_number
                        ? `${selectedDoctor.room_number}${selectedDoctor.floor_number ? ` · ${selectedDoctor.floor_number}` : ""}`
                        : "Ask at Reception"}
                    </span>
                  </span>
                </div>
              </div>
            ) : (
              <div
                role="alert"
                className="p-5 rounded-[14px] bg-amber-50 border border-amber-200 text-amber-900 text-sm font-semibold text-left"
              >
                No slot was reserved because an authorized staff session is not active on this touch terminal. Please use the Voice Assistant on the home screen to complete booking or ask at Reception.
              </div>
            )}

            <div className="flex flex-col sm:flex-row items-center gap-3 pt-2">
              {onNavigateToClinic && (
                <button
                  type="button"
                  onClick={() => onNavigateToClinic(selectedDoctor.department_name)}
                  className="vc-pressable w-full sm:flex-1 py-4 px-6 rounded-[14px] bg-[#0b4f4a] hover:bg-[#093e3a] text-white font-bold text-base min-h-[56px] flex items-center justify-center gap-2"
                >
                  <MapPin className="w-5 h-5" aria-hidden="true" />
                  <span>{t.directionsToRoom}</span>
                </button>
              )}
              <button
                type="button"
                onClick={onBack}
                className="vc-pressable w-full sm:w-auto py-4 px-8 rounded-[14px] border border-slate-300 hover:bg-slate-100 text-slate-800 font-bold text-base min-h-[56px]"
              >
                {t.doneBtn}
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
