"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import QRCode from "qrcode";
import { CheckCircle2, ExternalLink, Printer, ShieldCheck } from "lucide-react";

export interface DigitalReceiptProps {
  hospitalName?: string;
  tokenNumber: string;
  doctorName: string;
  departmentName?: string;
  slotLabel: string;
  trackingReference?: string | null;
  trackingSecret?: string | null;
  emailAlertsEnabled?: boolean;
}

export function DigitalReceipt({
  hospitalName = "SayVia Hospital",
  tokenNumber,
  doctorName,
  departmentName,
  slotLabel,
  trackingReference,
  trackingSecret,
  emailAlertsEnabled = false,
}: DigitalReceiptProps) {
  const [qrSvg, setQrSvg] = useState<string>("");

  useEffect(() => {
    if (!trackingReference || typeof window === "undefined") return;
    // Encode only the tracking route + reference in the QR code (never private patient details or reusable secret).
    const trackUrl = `${window.location.origin}/track?ref=${encodeURIComponent(trackingReference)}`;
    QRCode.toString(trackUrl, { type: "svg", width: 132, margin: 1 })
      .then((svg) => setQrSvg(svg))
      .catch(() => setQrSvg(""));
  }, [trackingReference]);

  const handleOpenTracker = () => {
    if (typeof window === "undefined" || !trackingReference) return;
    try {
      if (trackingSecret) {
        window.sessionStorage.setItem(
          "sayvia.pending_tracking_exchange",
          JSON.stringify({ trackingReference, trackingSecret }),
        );
      }
    } catch {
      // Ignore storage error
    }
  };

  return (
    <div
      className="rounded-2xl border border-[#cde6df] bg-white p-5 shadow-sm print:shadow-none print:border-slate-300"
      data-testid="digital-receipt"
    >
      <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#0b4f4a]">
            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
            <span>Confirmed Appointment Receipt</span>
          </div>
          <h3 className="mt-1 font-display text-lg font-extrabold text-slate-900">
            {hospitalName}
          </h3>
        </div>
        <div className="rounded-xl bg-[#e6f3f1] px-3.5 py-2 text-center">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#0b4f4a]">
            Token
          </div>
          <div className="font-display text-2xl font-extrabold text-[#0b4f4a]">
            {tokenNumber}
          </div>
        </div>
      </div>

      <div className="mt-4 grid gap-4 sm:grid-cols-[1fr_auto] items-center">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-sm">
          <div>
            <dt className="text-xs font-medium text-slate-500">Doctor</dt>
            <dd className="font-semibold text-slate-900">{doctorName}</dd>
          </div>
          {departmentName ? (
            <div>
              <dt className="text-xs font-medium text-slate-500">Department</dt>
              <dd className="font-semibold text-slate-900">{departmentName}</dd>
            </div>
          ) : null}
          <div>
            <dt className="text-xs font-medium text-slate-500">Date & Time</dt>
            <dd className="font-semibold text-slate-900">{slotLabel}</dd>
          </div>
          {trackingReference ? (
            <div>
              <dt className="text-xs font-medium text-slate-500">Tracking ID</dt>
              <dd className="font-mono font-bold text-[#0e5888]">{trackingReference}</dd>
            </div>
          ) : null}
          <div>
            <dt className="text-xs font-medium text-slate-500">Email Alerts</dt>
            <dd className="font-semibold text-slate-800">
              {emailAlertsEnabled ? "Enabled" : "Optional (manage in tracker)"}
            </dd>
          </div>
        </dl>

        {trackingReference ? (
          <div className="flex flex-col items-center rounded-xl border border-slate-200 bg-slate-50 p-3">
            {qrSvg ? (
              <div
                aria-label={`QR code for tracking reference ${trackingReference}`}
                className="h-[112px] w-[112px] [&>svg]:h-full [&>svg]:w-full"
                dangerouslySetInnerHTML={{ __html: qrSvg }}
              />
            ) : (
              <div className="flex h-[112px] w-[112px] items-center justify-center text-xs text-slate-500">
                {trackingReference}
              </div>
            )}
            <span className="mt-1.5 text-[11px] font-medium text-slate-600">
              Scan to track turn
            </span>
          </div>
        ) : null}
      </div>

      {trackingSecret ? (
        <div className="mt-3 flex items-start gap-2 rounded-xl bg-amber-50/80 border border-amber-200 px-3 py-2 text-xs text-amber-900">
          <ShieldCheck className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" aria-hidden="true" />
          <span>
            Save your Tracking ID (<strong>{trackingReference}</strong>) and private access code{" "}
            <code className="rounded bg-white px-1.5 py-0.5 font-mono font-semibold">
              {trackingSecret}
            </code>{" "}
            before leaving this shared kiosk.
          </span>
        </div>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-2.5 print:hidden">
        {trackingReference ? (
          <Link
            href={`/track?ref=${encodeURIComponent(trackingReference)}`}
            onClick={handleOpenTracker}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#0e5888] px-4 py-2 text-xs font-bold text-white hover:bg-[#0b476e]"
          >
            <span>Open Live Tracker</span>
            <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        ) : null}
        <button
          type="button"
          onClick={() => window.print()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50"
        >
          <Printer className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Print Receipt</span>
        </button>
      </div>
    </div>
  );
}
