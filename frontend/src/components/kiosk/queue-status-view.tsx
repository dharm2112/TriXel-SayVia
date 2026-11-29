"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  Clock,
  Search,
  ShieldCheck,
} from "lucide-react";
import { TRANSLATIONS } from "@/lib/i18n";
import { animatePageEntrance } from "@/lib/motion";
import {
  connectQueueWebSocket,
  fetchPublicQueueStatus,
  type PublicQueueStatus,
} from "@/lib/queue-api";
import { type VoiceLanguage } from "@/lib/voice";

interface QueueStatusViewProps {
  language: VoiceLanguage;
  onBack: () => void;
}

export function QueueStatusView({ language, onBack }: QueueStatusViewProps) {
  const t = TRANSLATIONS[language];
  const containerRef = useRef<HTMLDivElement>(null);
  const [tokenInput, setTokenInput] = useState(() => {
    if (typeof window === "undefined") return "";
    try {
      return window.sessionStorage.getItem("voicecare.last_token") ?? "";
    } catch {
      return "";
    }
  });
  const [searchedToken, setSearchedToken] = useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    try {
      const saved = window.sessionStorage.getItem("voicecare.last_token");
      return saved ? saved.trim().toUpperCase() : null;
    } catch {
      return null;
    }
  });
  const [queueData, setQueueData] = useState<PublicQueueStatus | null>(null);
  const [liveServing, setLiveServing] = useState<string | null>(null);
  const [liveWaitingCount, setLiveWaitingCount] = useState<number>(0);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
    }
  }, []);

  const loadToken = useCallback(async (token: string) => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const data = await fetchPublicQueueStatus({ tokenNumber: token });
      setQueueData(data);
      if (data.current_serving_token) setLiveServing(data.current_serving_token);
    } catch (err) {
      setQueueData(null);
      setErrorMsg(err instanceof Error ? err.message : "Could not find queue token.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const disconnect = connectQueueWebSocket((snapshot) => {
      setLiveServing(snapshot.current_serving_token);
      setLiveWaitingCount(snapshot.waiting_count);
      if (searchedToken) {
        void loadToken(searchedToken);
      }
    });
    return disconnect;
  }, [searchedToken, loadToken]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = tokenInput.trim().toUpperCase();
    if (!cleaned) return;
    setSearchedToken(cleaned);
    void loadToken(cleaned);
  };

  return (
    <section ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <button
            onClick={onBack}
            className="vc-pressable inline-flex items-center gap-2 text-sm font-bold text-[#0b4f4a] hover:text-[#073b37] mb-2 py-1.5 px-3 -ml-2 rounded-[10px] hover:bg-[#e6f3f1]"
          >
            <ArrowLeft className="w-4 h-4" aria-hidden="true" />
            <span>{t.backToHome}</span>
          </button>
          <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">{t.queueTitle}</h1>
          <p className="text-base text-slate-600 mt-1">{t.queueSubtitle}</p>
          <div className="mt-2 inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#e6f3f1] border border-[#b8ded9] text-xs font-semibold text-[#0b4f4a]">
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" aria-hidden="true" />
            <span className="tabular-nums">Live Hospital Queue · {liveWaitingCount} waiting</span>
          </div>
        </div>
      </div>

      <form onSubmit={handleSearch} className="max-w-xl flex gap-3">
        <div className="relative flex-1">
          <label htmlFor="queue-token-input" className="sr-only">
            {t.enterTokenPlaceholder}
          </label>
          <Search className="w-5 h-5 absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            id="queue-token-input"
            type="text"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder={t.enterTokenPlaceholder}
            className="w-full pl-12 pr-5 py-4 rounded-xl border border-slate-300 font-mono font-bold text-xl text-slate-900 uppercase placeholder:normal-case placeholder:font-sans placeholder:font-normal placeholder:text-sm focus:ring-2 focus:ring-teal-600 min-h-[56px]"
          />
        </div>
        <button
          type="submit"
          disabled={loading}
          className="vc-pressable px-6 py-4 rounded-[12px] bg-[#0b4f4a] hover:bg-[#093e3a] disabled:opacity-60 text-white font-bold text-base min-h-[56px]"
        >
          {loading ? "..." : t.checkStatusBtn}
        </button>
      </form>

      {errorMsg && (
        <div role="alert" className="max-w-xl rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm font-semibold text-amber-900">
          {errorMsg}
        </div>
      )}

      <div className="grid md:grid-cols-2 gap-6 max-w-4xl" aria-live="polite">
        <div className="p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-teal-800 mb-2">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-ping" />
              <span>{t.currentServing}</span>
            </div>
            <div className="text-5xl font-black font-mono text-slate-900 tracking-wider my-3">
              {queueData?.current_serving_token || liveServing || "—"}
            </div>
            <p className="text-sm font-semibold text-slate-600">
              {queueData ? `${queueData.department_name} · ${queueData.doctor_name}` : "Real-time hospital queue board"}
            </p>
          </div>
          <div className="mt-6 pt-4 border-t border-slate-100 text-xs font-semibold text-slate-500 flex items-center gap-1.5">
            <Activity className="w-4 h-4 text-emerald-600" />
            <span>Synced via live WebSocket</span>
          </div>
        </div>

        <div className="p-6 rounded-2xl bg-gradient-to-br from-teal-900 to-teal-800 text-white shadow-sm flex flex-col justify-between">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-teal-200">
              {searchedToken ? `Token ${searchedToken}` : "Your Queue Token"}
            </span>
            <div className="text-4xl font-black font-mono tracking-wider mt-2">
              {queueData ? queueData.token_number : "Enter Token"}
            </div>
            {queueData && (
              <p className="mt-1 text-xs font-semibold uppercase tracking-wide text-teal-200">
                Status: {queueData.status}
              </p>
            )}
          </div>
          <div className="mt-6 pt-4 border-t border-teal-700/70 grid grid-cols-2 gap-4">
            <div>
              <div className="text-xs text-teal-200">Patients Ahead</div>
              <div className="text-2xl font-black">{queueData ? queueData.patients_ahead : "—"}</div>
            </div>
            <div>
              <div className="text-xs text-teal-200 flex items-center gap-1">
                <Clock className="w-3.5 h-3.5" />
                <span>Est. Wait</span>
              </div>
              <div className="text-2xl font-black">
                {queueData ? `~${queueData.estimated_wait_minutes} min` : "—"}
              </div>
              {queueData && (
                <div className="text-[10px] text-teal-200/80">Estimated wait time</div>
              )}
            </div>
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2 text-xs text-slate-500">
        <ShieldCheck className="w-4 h-4 text-teal-700" />
        <span>Live queue data is scoped to this hospital and updated automatically.</span>
      </div>
    </section>
  );
}
