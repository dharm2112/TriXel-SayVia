"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckSquare, Loader2, Mic, Pause, Play, RotateCcw, Square, Trash2, Wand2 } from "lucide-react";

import {
  applyDoctorDictation,
  extractDoctorDictation,
  transcribeDoctorDictation,
  type ClinicalExtractionResult,
} from "@/lib/doctor-api";
import { convertRecordingToWav } from "@/lib/voice";
import { DictationDiffEditor } from "@/components/doctor/dictation-diff-editor";

interface DoctorDictationPanelProps {
  hospitalId: string;
  encounterId: string;
  disabled?: boolean;
  onApplied: () => Promise<void> | void;
}

type MicStatus = "idle" | "recording" | "paused" | "processing" | "error";

const FIELD_LABELS: Array<{ key: string; label: string }> = [
  { key: "chief_complaint", label: "Chief Complaint" },
  { key: "presenting_history", label: "Presenting History" },
  { key: "past_medical_history", label: "Past Medical History" },
  { key: "examination_findings", label: "Examination Findings" },
  { key: "assessment", label: "Clinical Assessment" },
  { key: "diagnosis", label: "Diagnosis" },
  { key: "management_plan", label: "Management Plan" },
  { key: "patient_instructions", label: "Patient Instructions" },
  { key: "medications", label: "Medications -> Rx Draft" },
];

export function DoctorDictationPanel({
  hospitalId,
  encounterId,
  disabled = false,
  onApplied,
}: DoctorDictationPanelProps) {
  const [locale, setLocale] = useState<"en-IN" | "hi-IN" | "gu-IN">("en-IN");
  const [micStatus, setMicStatus] = useState<MicStatus>("idle");
  const [micError, setMicError] = useState<string | null>(null);
  const [durationSec, setDurationSec] = useState(0);
  const [level, setLevel] = useState(0);
  const [dictationId, setDictationId] = useState<string | null>(null);
  const [originalTranscript, setOriginalTranscript] = useState("");
  const [transcript, setTranscript] = useState("");
  const [clinicianReviewed, setClinicianReviewed] = useState(false);
  const [extraction, setExtraction] = useState<ClinicalExtractionResult | null>(null);
  const [selectedFields, setSelectedFields] = useState<Record<string, boolean>>({});
  const [busyExtract, setBusyExtract] = useState(false);
  const [busyApply, setBusyApply] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);
  const cancelledRef = useRef(false);

  const cleanupMedia = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      try {
        recorderRef.current.stop();
      } catch {
        // ignore stop errors on teardown
      }
    }
    recorderRef.current = null;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setLevel(0);
  };

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
      cleanupMedia();
    };
  }, [encounterId]);

  const startRecording = async () => {
    if (disabled) return;
    setMicError(null);
    setStatusMessage(null);
    cancelledRef.current = false;

    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setMicStatus("error");
      setMicError("Microphone recording is not supported in this browser. Use manual transcript entry below.");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      recorder.onstop = async () => {
        if (timerRef.current !== null) {
          window.clearInterval(timerRef.current);
          timerRef.current = null;
        }
        stream.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
        if (cancelledRef.current) {
          setMicStatus("idle");
          setDurationSec(0);
          return;
        }
        setMicStatus("processing");
        try {
          const rawBlob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
          const wavBlob = await convertRecordingToWav(rawBlob);
          const res = await transcribeDoctorDictation(hospitalId, encounterId, wavBlob, locale);
          setDictationId(res.dictation_id);
          setOriginalTranscript(res.confirmed_transcript);
          setTranscript(res.confirmed_transcript);
          setClinicianReviewed(false);
          setStatusMessage(`Transcribed in ${res.processing_ms} ms. Review and edit before extracting.`);
          setMicStatus("idle");
        } catch (err) {
          setMicStatus("error");
          setMicError(err instanceof Error ? err.message : "Transcription failed. Enter transcript manually.");
        }
      };

      recorder.start(250);
      setDurationSec(0);
      setMicStatus("recording");
      timerRef.current = window.setInterval(() => {
        setDurationSec((prev) => prev + 1);
        setLevel((prev) => (prev === 3 ? 1 : prev + 1));
      }, 1000);
    } catch (err) {
      setMicStatus("error");
      setMicError(
        err instanceof DOMException && err.name === "NotAllowedError"
          ? "Microphone permission denied. Allow microphone access or type your note below."
          : "Microphone unavailable. You can type or paste your dictation transcript below.",
      );
    }
  };

  const pauseOrResume = () => {
    const rec = recorderRef.current;
    if (!rec) return;
    if (rec.state === "recording") {
      rec.pause();
      setMicStatus("paused");
    } else if (rec.state === "paused") {
      rec.resume();
      setMicStatus("recording");
    }
  };

  const stopRecording = () => {
    cancelledRef.current = false;
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    }
  };

  const cancelRecording = () => {
    cancelledRef.current = true;
    cleanupMedia();
    setMicStatus("idle");
    setDurationSec(0);
  };

  const handleExtract = async () => {
    if (!transcript.trim()) return;
    setBusyExtract(true);
    setMicError(null);
    setStatusMessage(null);
    try {
      const res = await extractDoctorDictation(hospitalId, encounterId, {
        confirmed_transcript: transcript,
        locale,
        dictation_id: dictationId,
      });
      setDictationId(res.dictation_id);
      setExtraction(res.extraction);
      const defaults: Record<string, boolean> = {};
      if (res.extraction.chief_complaint) defaults.chief_complaint = true;
      if (res.extraction.presenting_history) defaults.presenting_history = true;
      if (res.extraction.past_medical_history) defaults.past_medical_history = true;
      if (res.extraction.examination_findings.length) defaults.examination_findings = true;
      if (res.extraction.clinician_assessment) defaults.assessment = true;
      if (res.extraction.clinician_stated_diagnosis) defaults.diagnosis = true;
      if (res.extraction.management_plan.length) defaults.management_plan = true;
      if (res.extraction.patient_instructions.length) defaults.patient_instructions = true;
      if (res.extraction.medications.length) defaults.medications = true;
      setSelectedFields(defaults);
      setStatusMessage("Structured draft extracted. Review uncertain items before applying.");
    } catch (err) {
      setMicError(err instanceof Error ? err.message : "Could not extract clinical fields.");
    } finally {
      setBusyExtract(false);
    }
  };

  const handleApply = async () => {
    if (!dictationId) return;
    const accepted = Object.entries(selectedFields)
      .filter(([, checked]) => checked)
      .map(([key]) => key);
    if (accepted.length === 0) return;

    setBusyApply(true);
    setMicError(null);
    try {
      const res = await applyDoctorDictation(hospitalId, encounterId, dictationId, {
        accepted_fields: accepted,
        create_prescription_draft: accepted.includes("medications"),
      });
      setStatusMessage(`Applied fields: ${res.applied_fields.join(", ")}`);
      setExtraction(null);
      await onApplied();
    } catch (err) {
      setMicError(err instanceof Error ? err.message : "Could not apply dictation draft.");
    } finally {
      setBusyApply(false);
    }
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-bold text-slate-900">AI-Assisted Doctor Dictation</h2>
          <p className="text-xs text-slate-500">
            Explicitly dictated information only. Nothing is saved or approved without your review.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Dictation language"
            value={locale}
            onChange={(e) => setLocale(e.target.value as "en-IN" | "hi-IN" | "gu-IN")}
            disabled={disabled || micStatus === "recording"}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700"
          >
            <option value="en-IN">English (India)</option>
            <option value="hi-IN">Hindi / Hinglish</option>
            <option value="gu-IN">Gujarati / Mixed</option>
          </select>

          {micStatus === "idle" || micStatus === "error" ? (
            <button
              type="button"
              disabled={disabled}
              onClick={startRecording}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0E5888] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#0B476E] disabled:opacity-50"
            >
              <Mic className="h-3.5 w-3.5" />
              Start Dictation
            </button>
          ) : micStatus === "processing" ? (
            <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-700">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Transcribing…
            </span>
          ) : (
            <div className="flex items-center gap-1.5">
              <span className="inline-flex items-center gap-1 rounded-lg bg-rose-50 px-2.5 py-1.5 text-xs font-mono font-semibold text-rose-700">
                <span className="h-2 w-2 rounded-full bg-rose-600 animate-pulse" />
                {Math.floor(durationSec / 60)}:{String(durationSec % 60).padStart(2, "0")}
                <span aria-hidden="true" className="ml-1 inline-flex gap-0.5 items-end h-3">
                  <span className={`w-0.5 bg-rose-500 ${level >= 1 ? "h-3" : "h-1"}`} />
                  <span className={`w-0.5 bg-rose-500 ${level >= 2 ? "h-2.5" : "h-1"}`} />
                  <span className={`w-0.5 bg-rose-500 ${level >= 3 ? "h-3" : "h-1.5"}`} />
                </span>
              </span>
              <button
                type="button"
                onClick={pauseOrResume}
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                {micStatus === "paused" ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                onClick={stopRecording}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-white"
              >
                <Square className="h-3 w-3" />
                Stop
              </button>
              <button
                type="button"
                onClick={cancelRecording}
                aria-label="Discard recording"
                className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs text-slate-500 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>
      </div>

      {micError && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 flex items-center justify-between gap-2">
          <span>{micError}</span>
          <button
            type="button"
            onClick={() => setMicError(null)}
            className="inline-flex items-center gap-1 font-semibold underline"
          >
            <RotateCcw className="h-3 w-3" /> Dismiss
          </button>
        </div>
      )}

      {statusMessage && (
        <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
          {statusMessage}
        </div>
      )}

      {originalTranscript && (
        <DictationDiffEditor
          originalTranscript={originalTranscript}
          editedDraft={transcript}
          onChangeDraft={(val) => {
            setTranscript(val);
            setClinicianReviewed(false);
          }}
          reviewStatus={clinicianReviewed ? "reviewed" : "draft"}
          onMarkReviewed={() => setClinicianReviewed(true)}
        />
      )}

      <div className="space-y-2">
        <label className="block text-xs font-semibold text-slate-700">
          Editable Transcript (Confirm before extraction)
          <textarea
            rows={3}
            disabled={disabled}
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
            placeholder="Dictate or type clinical summary (e.g. Chief complaint fever for 3 days. Tab Demo Medication A 500 mg BD for 5 days after food)..."
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm text-slate-800 focus:border-[#0E5888] focus:outline-none"
          />
        </label>
        <div className="flex justify-end gap-2">
          <button
            type="button"
            disabled={disabled || busyExtract || !transcript.trim()}
            onClick={handleExtract}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Wand2 className="h-3.5 w-3.5" />
            {busyExtract ? "Extracting…" : "Extract Structured Draft"}
          </button>
        </div>
      </div>

      {extraction && (
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wide text-slate-700">
              Review Extracted Fields ({extraction.detected_languages.join(", ")})
            </h3>
            <button
              type="button"
              disabled={disabled || busyApply}
              onClick={handleApply}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              <CheckSquare className="h-3.5 w-3.5" />
              {busyApply ? "Applying…" : "Apply Selected to Note & Rx Draft"}
            </button>
          </div>

          {extraction.uncertain_fields.length > 0 && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900 space-y-1">
              <div className="font-semibold flex items-center gap-1">
                <AlertTriangle className="h-3.5 w-3.5" /> Items flagged for clinician verification:
              </div>
              <ul className="list-disc pl-4">
                {extraction.uncertain_fields.map((u, idx) => (
                  <li key={idx}>
                    <span className="font-medium">{u.field}</span>: {u.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
            {FIELD_LABELS.map(({ key, label }) => {
              const value =
                key === "chief_complaint"
                  ? extraction.chief_complaint
                  : key === "presenting_history"
                    ? extraction.presenting_history
                    : key === "past_medical_history"
                      ? extraction.past_medical_history
                      : key === "examination_findings"
                        ? extraction.examination_findings.join("; ")
                        : key === "assessment"
                          ? extraction.clinician_assessment
                          : key === "diagnosis"
                            ? extraction.clinician_stated_diagnosis
                            : key === "management_plan"
                              ? extraction.management_plan.join("; ")
                              : key === "patient_instructions"
                                ? extraction.patient_instructions.join("; ")
                                : extraction.medications.length
                                  ? extraction.medications
                                      .map((m) => `${m.medication_name} ${m.strength ?? ""}${m.strength_unit ?? ""} ${m.frequency ?? ""} ${m.duration ?? ""}${m.duration_unit ?? ""}`.trim())
                                      .join(" | ")
                                  : null;
              if (!value) return null;
              return (
                <label key={key} className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white p-2.5">
                  <input
                    type="checkbox"
                    checked={Boolean(selectedFields[key])}
                    onChange={(e) => setSelectedFields((prev) => ({ ...prev, [key]: e.target.checked }))}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="font-semibold text-slate-900">{label}</div>
                    <div className="text-slate-600 break-words">{value}</div>
                  </div>
                </label>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
