"use client";

import { AlertTriangle, CheckCircle2, Pill } from "lucide-react";

export interface PharmacyPackInfo {
  medicineName: string;
  strength?: string;
  form?: string;
  quantity: string | number;
  batchNumber?: string;
  expiryDate?: string;
}

interface PharmacyComparisonCardProps {
  expected: PharmacyPackInfo;
  selected: PharmacyPackInfo;
  mismatchReasons?: string[];
}

export function PharmacyComparisonCard({
  expected,
  selected,
  mismatchReasons = [],
}: PharmacyComparisonCardProps) {
  const autoReasons: string[] = [];
  if (
    expected.medicineName.trim().toLowerCase() !==
    selected.medicineName.trim().toLowerCase()
  ) {
    autoReasons.push("Medicine name does not match prescription.");
  }
  if (
    expected.strength &&
    selected.strength &&
    expected.strength.trim().toLowerCase() !== selected.strength.trim().toLowerCase()
  ) {
    autoReasons.push("Strength differs from prescribed dose.");
  }
  const allMismatches = [...new Set([...mismatchReasons, ...autoReasons])];
  const hasMismatch = allMismatches.length > 0;

  return (
    <section
      aria-label="Prescription vs Selected Pack Comparison"
      className={`rounded-2xl border p-4 space-y-3 ${
        hasMismatch
          ? "border-rose-300 bg-rose-50/70"
          : "border-emerald-200 bg-emerald-50/40"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Pill className="h-4 w-4 text-[#2157a8]" aria-hidden="true" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-[#101e32]">
            Dispensing Verification Check
          </h3>
        </div>
        {hasMismatch ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-0.5 text-xs font-bold text-rose-900">
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" /> Mismatch Held
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-900">
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> Verified Match
          </span>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 text-xs">
        <div className="rounded-xl border border-[#dce4ee] bg-white p-3 space-y-1">
          <span className="block text-[10px] font-bold uppercase tracking-wider text-[#526175]">
            Expected Prescribed Item
          </span>
          <p className="font-bold text-[#101e32]">{expected.medicineName}</p>
          <p className="text-[#526175]">
            {[expected.strength, expected.form].filter(Boolean).join(" · ") || "Standard form"}
          </p>
          <p className="font-mono tabular-nums text-[#101e32]">Qty: {expected.quantity}</p>
        </div>

        <div className="rounded-xl border border-[#dce4ee] bg-white p-3 space-y-1">
          <span className="block text-[10px] font-bold uppercase tracking-wider text-[#526175]">
            Selected / Scanned Pack
          </span>
          <p className="font-bold text-[#101e32]">{selected.medicineName}</p>
          <p className="text-[#526175]">
            {[selected.strength, selected.form].filter(Boolean).join(" · ") || "Standard form"}
          </p>
          <p className="font-mono tabular-nums text-[#101e32]">
            Qty: {selected.quantity}
            {selected.batchNumber ? ` · Batch ${selected.batchNumber}` : ""}
            {selected.expiryDate ? ` · Exp ${selected.expiryDate}` : ""}
          </p>
        </div>
      </div>

      {hasMismatch && (
        <div
          role="alert"
          className="rounded-xl border border-rose-300 bg-white p-3 text-xs font-semibold text-rose-900"
        >
          <ul className="list-disc pl-4 space-y-0.5">
            {allMismatches.map((reason, idx) => (
              <li key={idx}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
