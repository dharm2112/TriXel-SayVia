"use client";

import { useCallback, useContext, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Camera, Pill, QrCode, RefreshCw, Search, VideoOff } from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import {
  fetchPharmacyDashboard,
  scanPharmacyQr,
  type PharmacyDashboardData,
} from "@/lib/pharmacy-api";
import { connectQueueWebSocket, fetchStaffWsTicket } from "@/lib/queue-api";

const STATUS_TABS = [
  { key: "", label: "All Orders" },
  { key: "pending", label: "Pending" },
  { key: "under_review", label: "Under Review" },
  { key: "preparing", label: "Preparing" },
  { key: "ready_for_collection", label: "Ready" },
  { key: "partially_dispensed", label: "Partial" },
  { key: "dispensed", label: "Completed" },
  { key: "clarification_required", label: "Clarification" },
];

function PharmacyDashboardInner() {
  const workspace = useContext(StaffWorkspaceContext);
  const router = useRouter();
  const [data, setData] = useState<PharmacyDashboardData | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [qrInput, setQrInput] = useState("");
  const [showQrModal, setShowQrModal] = useState(false);
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const scanTimerRef = useRef<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const hospitalId = workspace?.hospitalId ?? "";

  const stopCamera = useCallback(() => {
    if (scanTimerRef.current !== null) {
      window.clearInterval(scanTimerRef.current);
      scanTimerRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
  }, []);

  useEffect(() => {
    return () => {
      stopCamera();
    };
  }, [stopCamera]);

  const startCamera = useCallback(async () => {
    if (!hospitalId) return;
    setCameraError(null);
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setCameraError("Camera access is not supported in this browser. Enter the QR code manually below.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraActive(true);
      const BarcodeDetectorCtor = (
        window as unknown as {
          BarcodeDetector?: new (opts: { formats: string[] }) => {
            detect: (source: HTMLVideoElement) => Promise<Array<{ rawValue?: string }>>;
          };
        }
      ).BarcodeDetector;
      if (!BarcodeDetectorCtor) {
        setCameraError("Automatic QR frame decoding is unavailable here; enter the code manually.");
        return;
      }
      const detector = new BarcodeDetectorCtor({ formats: ["qr_code"] });
      scanTimerRef.current = window.setInterval(async () => {
        if (!videoRef.current || videoRef.current.readyState < 2) return;
        try {
          const codes = await detector.detect(videoRef.current);
          const value = codes.find((c) => c.rawValue)?.rawValue?.trim();
          if (value) {
            stopCamera();
            setQrInput(value);
            const res = await scanPharmacyQr(hospitalId, value);
            setShowQrModal(false);
            router.push(`/staff/pharmacy/orders/${res.pharmacy_order_id}`);
          }
        } catch {
          // Ignore transient frame decode errors
        }
      }, 450);
    } catch {
      stopCamera();
      setCameraError("Camera permission denied or unavailable. Enter the QR code manually below.");
    }
  }, [hospitalId, router, stopCamera]);

  const loadDashboard = useCallback(async () => {
    if (!hospitalId) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchPharmacyDashboard(hospitalId, statusFilter || undefined, searchQuery || undefined);
      setData(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load pharmacy worklist.");
    } finally {
      setLoading(false);
    }
  }, [hospitalId, statusFilter, searchQuery]);

  useEffect(() => {
    if (!hospitalId) return;
    let cancelled = false;
    void fetchPharmacyDashboard(hospitalId, statusFilter || undefined, searchQuery || undefined)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : "Could not load pharmacy worklist.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId, statusFilter, searchQuery]);

  useEffect(() => {
    if (!hospitalId) return;
    let fallbackTimer: ReturnType<typeof setInterval> | null = null;
    const stopWs = connectQueueWebSocket(() => {}, {
      hospitalId,
      getWsTicket: () => fetchStaffWsTicket(hospitalId),
      onAnyEvent: (ev) => {
        const evt = typeof ev.event === "string" ? ev.event : "";
        if (evt.startsWith("pharmacy.") || evt.startsWith("inventory.")) {
          void loadDashboard();
        }
      },
      onReconnect: () => {
        void loadDashboard();
      },
      onStatusChange: (status) => {
        if (status === "polling" && !fallbackTimer) {
          fallbackTimer = setInterval(() => void loadDashboard(), 25000);
        } else if (status === "connected" && fallbackTimer) {
          clearInterval(fallbackTimer);
          fallbackTimer = null;
        }
      },
    });
    return () => {
      stopWs();
      if (fallbackTimer) clearInterval(fallbackTimer);
    };
  }, [hospitalId, loadDashboard]);

  const handleScanSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!workspace?.hospitalId || !qrInput.trim()) return;
    setErrorMsg(null);
    try {
      const order = await scanPharmacyQr(workspace.hospitalId, qrInput.trim());
      setShowQrModal(false);
      router.push(`/staff/pharmacy/orders/${order.pharmacy_order_id}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Invalid or ineligible prescription QR.");
    }
  };

  if (!workspace?.identity) return null;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-4">
        <div>
          <p className="text-xs font-bold uppercase tracking-wider text-[#0E5888]">SayVia · Pharmacy Workspace</p>
          <h1 className="text-2xl font-bold text-slate-900">Pharmacy Worklist &amp; Dispensing</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => setShowQrModal(true)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E]"
          >
            <QrCode className="h-4 w-4" /> Scan / Enter Rx QR
          </button>
          <button
            type="button"
            onClick={() => void loadDashboard()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
      </header>

      {errorMsg && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {errorMsg}
        </div>
      )}

      {data && (
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
          {[
            ["Pending", data.metrics.pending],
            ["Review", data.metrics.under_review],
            ["Preparing", data.metrics.preparing],
            ["Ready", data.metrics.ready_for_collection],
            ["Partial", data.metrics.partially_dispensed],
            ["Dispensed", data.metrics.dispensed],
            ["Clarification", data.metrics.clarification_required],
          ].map(([label, val]) => (
            <div key={String(label)} className="rounded-xl border border-slate-200 bg-white p-3.5">
              <p className="text-[11px] font-semibold uppercase text-slate-500">{label}</p>
              <p className="mt-1 text-xl font-bold text-slate-900">{val}</p>
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {STATUS_TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setStatusFilter(t.key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                statusFilter === t.key
                  ? "bg-[#0E5888] text-white"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="relative min-w-[240px]">
          <Search className="h-3.5 w-3.5 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search Rx ref, MRN, or patient…"
            className="w-full rounded-xl border border-slate-200 bg-white pl-8 pr-3 py-1.5 text-xs focus:border-[#0E5888] focus:outline-none"
          />
        </div>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        {!data || data.orders.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            <Pill className="h-8 w-8 mx-auto mb-2 text-slate-300" />
            No pharmacy orders match the current filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="px-4 py-3 font-semibold">Pharmacy Ref</th>
                  <th className="px-4 py-3 font-semibold">Rx Ref</th>
                  <th className="px-4 py-3 font-semibold">Patient</th>
                  <th className="px-4 py-3 font-semibold">Prescribing Doctor</th>
                  <th className="px-4 py-3 font-semibold">Status</th>
                  <th className="px-4 py-3 font-semibold text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.orders.map((ord) => (
                  <tr key={ord.pharmacy_order_id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-mono font-semibold text-slate-900">{ord.pharmacy_reference}</td>
                    <td className="px-4 py-3 font-mono text-slate-700">{ord.prescription_reference}</td>
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">{ord.patient_name}</div>
                      <div className="text-[11px] text-slate-500">{ord.patient_mrn ?? "No MRN"}</div>
                    </td>
                    <td className="px-4 py-3 text-slate-700">{ord.doctor_name}</td>
                    <td className="px-4 py-3">
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold capitalize text-slate-800">
                        {ord.fulfillment_status.replaceAll("_", " ")}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        href={`/staff/pharmacy/orders/${ord.pharmacy_order_id}`}
                        className="inline-flex items-center rounded-lg bg-[#0E5888] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#0B476E]"
                      >
                        Open Order
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {showQrModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleScanSubmit} className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-bold text-slate-900">Scan or Enter Prescription QR</h2>
              <button
                type="button"
                onClick={() => (cameraActive ? stopCamera() : void startCamera())}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                {cameraActive ? <VideoOff className="h-3.5 w-3.5" /> : <Camera className="h-3.5 w-3.5" />}
                {cameraActive ? "Stop Camera" : "Use Camera"}
              </button>
            </div>
            {cameraActive && (
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-950">
                <video ref={videoRef} className="h-48 w-full object-cover" muted playsInline />
              </div>
            )}
            {cameraError && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
                {cameraError}
              </div>
            )}
            <p className="text-xs text-slate-500">
              Enter a SayVia QR payload (e.g. SAYVIA-RX:SV-RX-XXXXXX:V1:APPROVED) or prescription reference (SV-RX-XXXXXX).
            </p>
            <input
              type="text"
              required
              value={qrInput}
              onChange={(e) => setQrInput(e.target.value)}
              placeholder="SAYVIA-RX:SV-RX-XXXXXX:V1:APPROVED"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  stopCamera();
                  setShowQrModal(false);
                }}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded-lg bg-[#0E5888] px-4 py-1.5 text-xs font-semibold text-white"
              >
                Retrieve Prescription
              </button>
            </div>
          </form>
        </div>
      )}
      <SayviaCopilotPanel
        roleContext="pharmacist"
        hospitalId={hospitalId}
        compact
        title="SAYVIA Pharmacy Copilot"
        subtitle="Check active pending and preparing prescription orders"
      />
    </div>
  );
}

export default function PharmacyDashboardPage() {
  return (
    <StaffWorkspace>
      <PharmacyDashboardInner />
    </StaffWorkspace>
  );
}
