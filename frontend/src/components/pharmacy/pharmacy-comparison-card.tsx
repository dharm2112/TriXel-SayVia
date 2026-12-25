"use client";

import { AlertTriangle, CheckCircle2, Clock, PackageX, Pill, ShieldAlert, ShieldCheck } from "lucide-react";

export type PharmacyVerificationStatus =
  | "awaiting_selection"
  | "awaiting_verification"
  | "insufficient_information"
  | "verified_match"
  | "mismatch"
  | "expired"
  | "unavailable"
  | "authorized_override";

export type PharmacyOverrideState =
  | "override_unavailable"
  | "override_eligible"
  | "override_reason_entered"
  | "override_submitted"
  | "override_pending"
  | "override_authorized"
  | "override_rejected";

export interface PharmacyPackInfo {
  medicineName?: string;
  strength?: string;
  form?: string;
  quantity?: string | number;
  unit?: string;
  sku?: string;
  barcode?: string;
  scannedBarcode?: string;
  batchNumber?: string;
  expiryDate?: string;
}

interface PharmacyComparisonCardProps {
  expected: PharmacyPackInfo & {
    medicineName: string;
    quantity: string | number;
    expectedBarcode?: string | null;
    expectedBatchNumbers?: string[];
  };
  selected?: PharmacyPackInfo | null;
  mismatchReasons?: string[];
  inventoryEnabled?: boolean;
  inventoryMapped?: boolean;
  availableQuantity?: string | number | null;
  unitConversionFactor?: number;
  overrideReason?: string;
  overrideEligible?: boolean;
  overrideState?: PharmacyOverrideState;
  hospitalTimezone?: string;
  referenceDate?: string;
}

const STATUS_META: Record<
  PharmacyVerificationStatus,
  { label: string; badgeClass: string; boxClass: string }
> = {
  awaiting_selection: {
    label: "Awaiting selection",
    badgeClass: "border-slate-300 bg-slate-100 text-slate-800",
    boxClass: "border-slate-200 bg-slate-50/60",
  },
  awaiting_verification: {
    label: "Awaiting verification",
    badgeClass: "border-amber-300 bg-amber-100 text-amber-900",
    boxClass: "border-amber-200 bg-amber-50/50",
  },
  insufficient_information: {
    label: "Insufficient information",
    badgeClass: "border-amber-300 bg-amber-100 text-amber-900",
    boxClass: "border-amber-200 bg-amber-50/50",
  },
  verified_match: {
    label: "Verified match",
    badgeClass: "border-emerald-300 bg-emerald-100 text-emerald-900",
    boxClass: "border-emerald-200 bg-emerald-50/40",
  },
  mismatch: {
    label: "Mismatch",
    badgeClass: "border-rose-300 bg-rose-100 text-rose-900",
    boxClass: "border-rose-300 bg-rose-50/70",
  },
  expired: {
    label: "Expired",
    badgeClass: "border-rose-400 bg-rose-100 text-rose-950",
    boxClass: "border-rose-400 bg-rose-50/80",
  },
  unavailable: {
    label: "Unavailable",
    badgeClass: "border-slate-400 bg-slate-200 text-slate-900",
    boxClass: "border-slate-300 bg-slate-100/70",
  },
  authorized_override: {
    label: "Authorized override",
    badgeClass: "border-indigo-300 bg-indigo-100 text-indigo-900",
    boxClass: "border-indigo-300 bg-indigo-50/60",
  },
};

function parseQtyAndUnit(raw: string | number | undefined, explicitUnit?: string): { num: number | null; unit: string } {
  if (raw === undefined || raw === null) return { num: null, unit: (explicitUnit ?? "").trim().toLowerCase() };
  const text = String(raw).trim();
  const match = text.match(/^(\d+(?:\.\d+)?)\s*(.*)$/);
  if (!match) return { num: null, unit: (explicitUnit ?? "").trim().toLowerCase() };
  const num = Number(match[1]);
  const unit = (explicitUnit ?? match[2] ?? "").trim().toLowerCase();
  return { num: Number.isFinite(num) ? num : null, unit };
}

export function getHospitalLocalDateIso(timeZone = "Asia/Kolkata"): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  }
}

export function evaluatePharmacyVerification({
  expected,
  selected,
  mismatchReasons = [],
  inventoryEnabled,
  inventoryMapped,
  availableQuantity,
  unitConversionFactor = 1,
  overrideReason,
  overrideEligible = false,
  overrideState,
  hospitalTimezone = "Asia/Kolkata",
  referenceDate,
}: PharmacyComparisonCardProps): {
  status: PharmacyVerificationStatus;
  overrideStatus: PharmacyOverrideState;
  reasons: string[];
} {
  const todayIso = referenceDate ?? getHospitalLocalDateIso(hospitalTimezone);
  const trimmedReason = overrideReason?.trim() ?? "";
  const effectiveOverrideStatus: PharmacyOverrideState =
    overrideState ??
    (!overrideEligible
      ? "override_unavailable"
      : trimmedReason.length >= 5
        ? "override_reason_entered"
        : "override_eligible");
  const isServerConfirmedOverride = effectiveOverrideStatus === "override_authorized";

  if (inventoryEnabled && inventoryMapped === false && !isServerConfirmedOverride) {
    return {
      status: "unavailable",
      overrideStatus: effectiveOverrideStatus,
      reasons: ["No active mapped inventory product found for this medication."],
    };
  }
  if (availableQuantity !== undefined && availableQuantity !== null && Number(availableQuantity) <= 0 && !isServerConfirmedOverride) {
    return {
      status: "unavailable",
      overrideStatus: effectiveOverrideStatus,
      reasons: ["Available stock is 0 in pharmacy inventory."],
    };
  }

  const hasAnySelection = Boolean(
    selected &&
      (selected.medicineName?.trim() ||
        selected.sku?.trim() ||
        selected.scannedBarcode?.trim() ||
        selected.batchNumber?.trim())
  );
  if (!hasAnySelection) {
    return {
      status: "awaiting_selection",
      overrideStatus: effectiveOverrideStatus,
      reasons: ["Select an inventory pack or scan a product barcode/batch to begin verification."],
    };
  }

  const autoReasons: string[] = [];
  let isExpired = false;

  if (selected?.expiryDate && selected.expiryDate.trim() <= todayIso) {
    isExpired = true;
    autoReasons.push(`Selected batch expired on ${selected.expiryDate}.`);
  }

  if (
    selected?.medicineName &&
    expected.medicineName.trim().toLowerCase() !== selected.medicineName.trim().toLowerCase()
  ) {
    autoReasons.push("Medicine name does not match prescription.");
  }

  if (
    expected.strength &&
    selected?.strength &&
    expected.strength.trim().toLowerCase().replace(/\s+/g, "") !==
      selected.strength.trim().toLowerCase().replace(/\s+/g, "")
  ) {
    autoReasons.push("Strength differs from prescribed dose.");
  }

  if (
    expected.form &&
    selected?.form &&
    expected.form.trim().toLowerCase() !== selected.form.trim().toLowerCase()
  ) {
    autoReasons.push("Formulation differs from prescription.");
  }

  if (
    selected?.scannedBarcode?.trim() &&
    expected.expectedBarcode?.trim() &&
    selected.scannedBarcode.trim() !== expected.expectedBarcode.trim()
  ) {
    autoReasons.push("Scanned barcode does not match mapped inventory product.");
  }

  if (
    selected?.batchNumber?.trim() &&
    expected.expectedBatchNumbers &&
    expected.expectedBatchNumbers.length > 0 &&
    !expected.expectedBatchNumbers.some((b) => b.trim().toLowerCase() === selected.batchNumber!.trim().toLowerCase())
  ) {
    autoReasons.push("Selected batch does not match allocated FEFO/reserved batch.");
  }

  const expQty = parseQtyAndUnit(expected.quantity, expected.unit);
  const selQty = parseQtyAndUnit(selected?.quantity, selected?.unit);
  if (selQty.num !== null && selQty.num > 0 && expQty.num !== null) {
    const effectiveSelected = selQty.num * (unitConversionFactor > 0 ? unitConversionFactor : 1);
    if (effectiveSelected > expQty.num + 1e-6) {
      autoReasons.push("Selected quantity exceeds remaining prescribed quantity.");
    }
    if (expQty.unit && selQty.unit && expQty.unit !== selQty.unit && unitConversionFactor === 1) {
      autoReasons.push(`Unit mismatch: expected ${expQty.unit}, selected ${selQty.unit}.`);
    }
  }

  const allReasons = [...new Set([...mismatchReasons, ...autoReasons])];
  if (effectiveOverrideStatus === "override_rejected") {
    allReasons.push("Override rejected by server authorization check.");
  } else if (
    effectiveOverrideStatus === "override_reason_entered" ||
    effectiveOverrideStatus === "override_submitted" ||
    effectiveOverrideStatus === "override_pending"
  ) {
    allReasons.push("Override pending server authorization.");
  }

  if (isExpired) {
    if (isServerConfirmedOverride) {
      return { status: "authorized_override", overrideStatus: effectiveOverrideStatus, reasons: allReasons };
    }
    return { status: "expired", overrideStatus: effectiveOverrideStatus, reasons: allReasons };
  }

  if (allReasons.length > 0) {
    if (isServerConfirmedOverride) {
      return { status: "authorized_override", overrideStatus: effectiveOverrideStatus, reasons: allReasons };
    }
    return { status: "mismatch", overrideStatus: effectiveOverrideStatus, reasons: allReasons };
  }

  if (isServerConfirmedOverride) {
    return {
      status: "authorized_override",
      overrideStatus: effectiveOverrideStatus,
      reasons: ["Authorized pharmacist override confirmed by server."],
    };
  }

  const hasScanOrBatch = Boolean(selected?.scannedBarcode?.trim() || selected?.batchNumber?.trim());
  if (!hasScanOrBatch) {
    return {
      status: "awaiting_verification",
      overrideStatus: effectiveOverrideStatus,
      reasons: ["Scan product barcode or enter batch number to verify selected pack."],
    };
  }

  const hasIndependentIdentity = Boolean(
    selected?.medicineName?.trim() ||
      (selected?.sku?.trim() && selected?.scannedBarcode?.trim()) ||
      (selected?.barcode?.trim() && selected?.scannedBarcode?.trim())
  );
  const hasStrengthEvidence = !expected.strength || Boolean(selected?.strength?.trim());
  const hasExpiryEvidence = Boolean(selected?.expiryDate?.trim());
  if (!hasIndependentIdentity || !hasStrengthEvidence || !hasExpiryEvidence) {
    return {
      status: "insufficient_information",
      overrideStatus: effectiveOverrideStatus,
      reasons: [
        "Insufficient independent product, strength, or expiry evidence to confirm a full match.",
      ],
    };
  }

  return { status: "verified_match", overrideStatus: effectiveOverrideStatus, reasons: [] };
}

export function PharmacyComparisonCard(props: PharmacyComparisonCardProps) {
  const { expected, selected } = props;
  const { status, overrideStatus, reasons } = evaluatePharmacyVerification(props);
  const meta = STATUS_META[status];

  const renderIcon = () => {
    switch (status) {
      case "verified_match":
        return <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />;
      case "authorized_override":
        return <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />;
      case "awaiting_selection":
      case "awaiting_verification":
        return <Clock className="h-3.5 w-3.5" aria-hidden="true" />;
      case "unavailable":
        return <PackageX className="h-3.5 w-3.5" aria-hidden="true" />;
      case "insufficient_information":
        return <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />;
      default:
        return <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />;
    }
  };

  return (
    <section
      aria-label="Prescription vs Selected Pack Comparison"
      data-verification-status={status}
      data-override-status={overrideStatus}
      className={`rounded-2xl border p-4 space-y-3 ${meta.boxClass}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Pill className="h-4 w-4 text-[#2157a8]" aria-hidden="true" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-[#101e32]">
            Dispensing Verification Check
          </h3>
        </div>
        <span
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-bold ${meta.badgeClass}`}
        >
          {renderIcon()} {meta.label}
        </span>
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
            Selected / Scanned Inventory Pack
          </span>
          <p className="font-bold text-[#101e32]">
            {selected?.medicineName ?? (selected?.sku ? `Inventory SKU ${selected.sku}` : "No product selected")}
          </p>
          <p className="text-[#526175]">
            {[selected?.strength, selected?.form].filter(Boolean).join(" · ") || "Unverified strength/form"}
          </p>
          <p className="font-mono tabular-nums text-[#101e32]">
            Qty: {selected?.quantity ?? "0"}
            {selected?.batchNumber ? ` · Batch ${selected.batchNumber}` : ""}
            {selected?.expiryDate ? ` · Exp ${selected.expiryDate}` : ""}
          </p>
        </div>
      </div>

      {reasons.length > 0 && (
        <div
          role={status === "mismatch" || status === "expired" || status === "unavailable" ? "alert" : "status"}
          className="rounded-xl border border-slate-200 bg-white p-3 text-xs font-medium text-slate-800"
        >
          <ul className="list-disc pl-4 space-y-0.5">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
