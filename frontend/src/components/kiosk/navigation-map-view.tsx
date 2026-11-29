"use client";

import { useMemo, useState } from "react";
import {
  Accessibility,
  ArrowLeft,
  Footprints,
  Navigation,
  Volume2,
  VolumeX,
} from "lucide-react";
import { speechAudio } from "@/lib/audio-tts";
import { type Location, type NavigationRoute } from "@/lib/directory";
import { TRANSLATIONS } from "@/lib/i18n";
import { computeMockRoute } from "@/lib/mock-data";
import { type VoiceLanguage } from "@/lib/voice";

interface NavigationMapViewProps {
  locations: Location[];
  initialDestinationName?: string;
  language: VoiceLanguage;
  onBack: () => void;
}

export function NavigationMapView({
  locations,
  initialDestinationName,
  language,
  onBack,
}: NavigationMapViewProps) {
  const t = TRANSLATIONS[language];

  // Default origin is Main Entrance / Kiosk
  const defaultOrigin = locations.find((l) => l.kind === "entrance") ?? locations[0];
  const defaultDest = initialDestinationName
    ? locations.find((l) => l.name.toLowerCase().includes(initialDestinationName.toLowerCase())) ??
      locations[3]
    : locations[3];

  const [originId, setOriginId] = useState<string>(defaultOrigin?.location_id ?? "");
  const [destId, setDestId] = useState<string>(defaultDest?.location_id ?? "");
  const [accessibleOnly, setAccessibleOnly] = useState(false);
  const [isSpeakingRoute, setIsSpeakingRoute] = useState(false);

  // Compute route directly as derived state
  const route: NavigationRoute | null = useMemo(() => {
    if (originId && destId && originId !== destId) {
      return computeMockRoute(originId, destId, accessibleOnly);
    }
    return null;
  }, [originId, destId, accessibleOnly]);

  const handleReadAloud = () => {
    if (!route) return;

    if (isSpeakingRoute) {
      speechAudio.stop();
      setIsSpeakingRoute(false);
      return;
    }

    const narration = `${t.turnDirections}. ${route.steps
      .map((s, idx) => `Step ${idx + 1}: ${s.location_name}`)
      .join(". ")}. Total distance is approximately ${route.total_distance_meters} meters.`;

    speechAudio.speak(
      narration,
      language,
      () => setIsSpeakingRoute(true),
      () => setIsSpeakingRoute(false),
      () => setIsSpeakingRoute(false),
    );
  };

  const originLocation = locations.find((l) => l.location_id === originId);
  const destLocation = locations.find((l) => l.location_id === destId);

  return (
    <section className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header & Back */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <button
            onClick={() => {
              speechAudio.stop();
              onBack();
            }}
            className="inline-flex items-center gap-2 text-sm font-bold text-teal-800 hover:text-teal-950 mb-2 transition-colors py-1.5 px-3 -ml-2 rounded-xl hover:bg-teal-50"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t.backToHome}</span>
          </button>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">{t.navTitle}</h1>
          <p className="text-base text-slate-600 mt-1">{t.navSubtitle}</p>
        </div>

        {/* Read aloud action */}
        {route && (
          <button
            type="button"
            onClick={handleReadAloud}
            className={`flex items-center gap-2 px-5 py-3 rounded-xl font-bold text-sm shadow-xs transition-all min-h-[50px] ${
              isSpeakingRoute
                ? "bg-amber-600 text-white animate-pulse"
                : "bg-teal-700 hover:bg-teal-800 text-white"
            }`}
          >
            {isSpeakingRoute ? (
              <>
                <VolumeX className="w-4 h-4" />
                <span>{t.stopReadingBtn}</span>
              </>
            ) : (
              <>
                <Volume2 className="w-4 h-4" />
                <span>{t.readAloudBtn}</span>
              </>
            )}
          </button>
        )}
      </div>

      <div className="grid lg:grid-cols-12 gap-6 items-start">
        {/* Controls Column */}
        <div className="lg:col-span-5 space-y-5 bg-white p-6 rounded-2xl border border-slate-200/90 shadow-2xs">
          <div className="space-y-4">
            <div>
              <label
                htmlFor="nav-origin"
                className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5"
              >
                {t.originLabel}
              </label>
              <select
                id="nav-origin"
                value={originId}
                onChange={(e) => setOriginId(e.target.value)}
                className="w-full px-4 py-3 rounded-xl border border-slate-300 bg-white font-medium text-slate-900 focus:ring-2 focus:ring-teal-600 min-h-[50px]"
              >
                {locations.map((loc) => (
                  <option key={loc.location_id} value={loc.location_id}>
                    {loc.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="nav-destination"
                className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5"
              >
                {t.destinationLabel}
              </label>
              <select
                id="nav-destination"
                value={destId}
                onChange={(e) => setDestId(e.target.value)}
                className="w-full px-4 py-3 rounded-xl border border-slate-300 bg-white font-medium text-slate-900 focus:ring-2 focus:ring-teal-600 min-h-[50px]"
              >
                {locations.map((loc) => (
                  <option key={loc.location_id} value={loc.location_id}>
                    {loc.name}
                  </option>
                ))}
              </select>
            </div>

            {/* Accessible route toggle */}
            <label
              htmlFor="nav-accessible-route"
              className="flex items-center gap-3 p-3.5 rounded-xl border border-teal-200 bg-teal-50/60 cursor-pointer min-h-[52px]"
            >
              <input
                id="nav-accessible-route"
                type="checkbox"
                checked={accessibleOnly}
                onChange={(e) => setAccessibleOnly(e.target.checked)}
                className="w-5 h-5 rounded text-teal-700 focus:ring-teal-600"
              />
              <div className="flex items-center gap-2 text-sm font-bold text-teal-950">
                <Accessibility className="w-4 h-4 text-teal-700" aria-hidden="true" />
                <span>{t.accessibleRouteToggle}</span>
              </div>
            </label>
          </div>

          {/* Turn-by-turn steps */}
          {route && (
            <div className="space-y-4 pt-4 border-t border-slate-200">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                  <Footprints className="w-4 h-4 text-teal-700" />
                  <span>{t.totalDistance}</span>
                </span>
                <span className="text-xl font-black text-teal-900 font-mono">
                  ~{route.total_distance_meters} meters
                </span>
              </div>

              <div className="space-y-2.5">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  {t.turnDirections}:
                </h3>
                <ol className="space-y-2">
                  {route.steps.map((step, idx) => (
                    <li
                      key={idx}
                      className="flex items-start gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200 text-sm font-semibold text-slate-800"
                    >
                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-teal-800 text-white text-xs font-bold mt-0.5">
                        {idx + 1}
                      </span>
                      <span>{step.location_name}</span>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          )}
        </div>

        {/* Interactive SVG Floor Map Column */}
        <div className="lg:col-span-7 bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-md">
          <div className="flex items-center justify-between mb-3 px-2">
            <span className="text-xs font-bold uppercase tracking-wider text-teal-800 flex items-center gap-1.5">
              <Navigation className="w-4 h-4 text-teal-700" />
              <span>Architectural Floor Plan · Level 0 (Ground)</span>
            </span>
            <span className="text-xs font-medium text-slate-500">Tap room nodes to set route</span>
          </div>

          <div className="relative w-full aspect-16/10 rounded-xl overflow-hidden bg-slate-950 border border-slate-800 shadow-inner">
            <svg
              viewBox="0 0 900 600"
              className="w-full h-full select-none"
              style={{ background: "#060d17" }}
            >
              {/* Floor Drafting Grid */}
              <defs>
                <pattern id="floor-blueprint-grid" width="45" height="45" patternUnits="userSpaceOnUse">
                  <path d="M 45 0 L 0 0 0 45" fill="none" stroke="#132338" strokeWidth="0.8" />
                </pattern>
                <linearGradient id="route-line-gradient" x1="0%" y1="0%" x2="100%" y2="0%">
                  <stop offset="0%" stopColor="#14b8a6" />
                  <stop offset="100%" stopColor="#38bdf8" />
                </linearGradient>
              </defs>
              <rect width="900" height="600" fill="url(#floor-blueprint-grid)" />

              {/* Exterior Shell */}
              <rect x="50" y="50" width="800" height="500" rx="20" fill="none" stroke="#334155" strokeWidth="3.5" />

              {/* Department Rooms */}
              {/* Lobby */}
              <rect x="70" y="380" width="180" height="150" rx="10" fill="#0c1929" stroke="#38bdf8" strokeWidth="1.5" />
              <text x="160" y="470" fill="#94a3b8" fontSize="11" fontWeight="bold" textAnchor="middle" letterSpacing="0.05em">MAIN LOBBY & KIOSK</text>

              {/* Reception Counter */}
              <rect x="220" y="270" width="160" height="90" rx="10" fill="#0c1929" stroke="#2dd4bf" strokeWidth="1.5" />
              <text x="300" y="325" fill="#94a3b8" fontSize="11" fontWeight="bold" textAnchor="middle" letterSpacing="0.05em">RECEPTION DESK</text>

              {/* Pharmacy */}
              <rect x="270" y="420" width="160" height="110" rx="10" fill="#0c1929" stroke="#38bdf8" strokeWidth="1.5" />
              <text x="350" y="480" fill="#94a3b8" fontSize="11" fontWeight="bold" textAnchor="middle" letterSpacing="0.05em">PHARMACY DISPENSE</text>

              {/* OPD Waiting */}
              <rect x="420" y="110" width="160" height="130" rx="10" fill="#0c1929" stroke="#2dd4bf" strokeWidth="1.5" />
              <text x="500" y="180" fill="#94a3b8" fontSize="11" fontWeight="bold" textAnchor="middle" letterSpacing="0.05em">OPD CLINICS</text>

              {/* Cardiology Center */}
              <rect x="590" y="90" width="160" height="120" rx="10" fill="#0c1929" stroke="#38bdf8" strokeWidth="1.5" />
              <text x="670" y="155" fill="#94a3b8" fontSize="11" fontWeight="bold" textAnchor="middle" letterSpacing="0.05em">CARDIOLOGY (102)</text>

              {/* Radiology Lab */}
              <rect x="570" y="280" width="170" height="120" rx="10" fill="#0c1929" stroke="#a855f7" strokeWidth="1.5" />
              <text x="655" y="345" fill="#d8b4fe" fontSize="11" fontWeight="bold" textAnchor="middle" letterSpacing="0.05em">RADIOLOGY & LAB</text>

              {/* Emergency Wing */}
              <rect x="730" y="380" width="105" height="150" rx="10" fill="#2d0b0e" stroke="#ef4444" strokeWidth="2.5" />
              <text x="782" y="460" fill="#fca5a5" fontSize="11" fontWeight="black" textAnchor="middle" letterSpacing="0.05em">EMERGENCY</text>

              {/* Animated Path Line */}
              {originLocation && destLocation && originLocation !== destLocation && (
                <g>
                  <path
                    d={`M ${originLocation.x} ${originLocation.y} Q ${(originLocation.x + destLocation.x) / 2} ${(originLocation.y + destLocation.y) / 2 - (accessibleOnly ? 35 : -25)} ${destLocation.x} ${destLocation.y}`}
                    fill="none"
                    stroke="url(#route-line-gradient)"
                    strokeWidth="6"
                    strokeDasharray="10 8"
                    strokeLinecap="round"
                    className="animate-pulse"
                  />
                  {/* Traveling Beacon Beacon Head */}
                  <circle
                    cx={destLocation.x}
                    cy={destLocation.y}
                    r="8"
                    fill="#38bdf8"
                    className="animate-ping"
                    opacity="0.75"
                  />
                </g>
              )}

              {/* Interactive Location Nodes */}
              {locations.map((loc) => {
                const isOrigin = loc.location_id === originId;
                const isDest = loc.location_id === destId;

                let nodeColor = "#0f766e";
                if (loc.kind === "emergency") nodeColor = "#dc2626";
                if (isOrigin) nodeColor = "#10b981";
                if (isDest) nodeColor = "#0284c7";

                return (
                  <g
                    key={loc.location_id}
                    role="button"
                    tabIndex={0}
                    aria-label={`Set destination to ${loc.name}`}
                    onClick={() => {
                      if (originId !== loc.location_id) {
                        setDestId(loc.location_id);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        if (originId !== loc.location_id) {
                          setDestId(loc.location_id);
                        }
                      }
                    }}
                    className="cursor-pointer transition-transform hover:scale-110"
                  >
                    {/* Glowing outer circle if active */}
                    {(isOrigin || isDest) && (
                      <circle
                        cx={loc.x}
                        cy={loc.y}
                        r="24"
                        fill={nodeColor}
                        opacity="0.3"
                        className="animate-ping"
                      />
                    )}
                    <circle
                      cx={loc.x}
                      cy={loc.y}
                      r="11"
                      fill={nodeColor}
                      stroke="#ffffff"
                      strokeWidth="2.5"
                    />
                    <text
                      x={loc.x}
                      y={loc.y - 15}
                      fill="#f8fafc"
                      fontSize="10"
                      fontWeight="bold"
                      textAnchor="middle"
                      className="drop-shadow-sm font-sans"
                    >
                      {loc.name.split(" ")[0]}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        </div>
      </div>
    </section>
  );
}
