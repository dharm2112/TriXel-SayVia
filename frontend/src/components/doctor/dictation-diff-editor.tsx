"use client";

import { AlertTriangle, CheckCircle2, FileEdit, Lock } from "lucide-react";

interface DictationDiffEditorProps {
  originalTranscript: string;
  editedDraft: string;
  onChangeDraft: (nextValue: string) => void;
  uncertainPhrases?: string[];
  reviewStatus: "draft" | "reviewed" | "signed";
  onMarkReviewed?: () => void;
}

export function DictationDiffEditor({
  originalTranscript,
  editedDraft,
  onChangeDraft,
  uncertainPhrases = [],
  reviewStatus,
  onMarkReviewed,
}: DictationDiffEditorProps) {
  const isSigned = reviewStatus === "signed";

  return (
    <section
      aria-label="Clinical Dictation Review"
      className="rounded-2xl border border-[#dce4ee] bg-white p-4 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#eef2f6] pb-2.5">
        <div className="flex items-center gap-2">
          <FileEdit className="h-4 w-4 text-[#2157a8]" aria-hidden="true" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-[#101e32]">
            Dictation Transcript &amp; Clinician Draft
          </h3>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
            isSigned
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : reviewStatus === "reviewed"
              ? "border-sky-200 bg-sky-50 text-sky-800"
              : "border-amber-200 bg-amber-50 text-amber-800"
          }`}
        >
          {isSigned ? (
            <>
              <Lock className="h-3 w-3" aria-hidden="true" /> Signed &amp; Finalized
            </>
          ) : reviewStatus === "reviewed" ? (
            <>
              <CheckCircle2 className="h-3 w-3" aria-hidden="true" /> Clinician Reviewed
            </>
          ) : (
            "Draft — Requires Clinician Review"
          )}
        </span>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-xl border border-[#dce4ee] bg-[#f5f8fc] p-3 space-y-1.5">
          <span className="block text-[11px] font-semibold uppercase tracking-wide text-[#526175]">
            Original Spoken Transcript (Read-Only)
          </span>
          <p className="whitespace-pre-wrap text-xs leading-relaxed text-[#334155]">
            {originalTranscript || "No spoken transcript recorded."}
          </p>
          {uncertainPhrases.length > 0 && (
            <div className="mt-2 rounded-lg border border-amber-300 bg-amber-50 p-2 text-[11px] text-amber-900">
              <strong className="inline-flex items-center gap-1">
                <AlertTriangle className="h-3 w-3" aria-hidden="true" /> Uncertain phrases to verify:
              </strong>{" "}
              {uncertainPhrases.join(", ")}
            </div>
          )}
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="clinician-dictation-draft"
            className="block text-[11px] font-semibold uppercase tracking-wide text-[#101e32]"
          >
            Clinician-Edited Draft
          </label>
          <textarea
            id="clinician-dictation-draft"
            rows={5}
            readOnly={isSigned}
            value={editedDraft}
            onChange={(e) => onChangeDraft(e.target.value)}
            className="w-full rounded-xl border border-[#dce4ee] bg-white p-3 text-xs leading-relaxed text-[#101e32] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2157a8] read-only:bg-slate-50"
          />
          {!isSigned && onMarkReviewed && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onMarkReviewed}
                className="rounded-lg bg-[#2157a8] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1a468a] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2157a8]"
              >
                Mark Clinician Reviewed
              </button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
