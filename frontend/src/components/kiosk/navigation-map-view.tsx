"use client";

import { useEffect, useState } from "react";
import {
  Accessibility,
  ArrowLeft,
  Footprints,
  Layers,
  Minus,
  Navigation,
  Plus,
  RotateCcw,
  Volume2,
  VolumeX,
} from "lucide-react";
import { speechAudio } from "@/lib/audio-tts";
import {
  fetchNavigationRoute,
  NavigationRouteError,
  type Location,
  type NavigationRoute,
} from "@/lib/directory";
import { TRANSLATIONS } from "@/lib/i18n";
import { type VoiceLanguage } from "@/lib/voice";
import { FloorGuide3D } from "@/components/kiosk/floor-guide-3d";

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
  const [route, setRoute] = useState<NavigationRoute | null>(null);
  const [isLoadingRoute, setIsLoadingRoute] = useState(false);
  const [routeError, setRouteError] = useState("");

  // Isometric map view controls
  const [activeFloor, setActiveFloor] = useState<number>(0);
  const [zoomLevel, setZoomLevel] = useState<number>(1);

  // Compute route via real backend navigation API (no mock fallback)
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    void Promise.resolve().then(async () => {
      if (!active) return;

      if (!originId || !destId) {
        setRoute(null);
        setRouteError("");
        setIsLoadingRoute(false);
        return;
      }

      if (originId === destId) {
        setRoute(null);
        setRouteError("Starting point and destination are the same.");
        setIsLoadingRoute(false);
        return;
      }

      setIsLoadingRoute(true);
      setRoute(null);
      setRouteError("");

      try {
        const validatedRoute = await fetchNavigationRoute({
          origin_location_id: originId,
          destination_location_id: destId,
          accessible_only: accessibleOnly,
          signal: controller.signal,
        });
        if (active) {
          setRoute(validatedRoute);
        }
      } catch (err) {
        if (!active || (err instanceof DOMException && err.name === "AbortError")) {
          return;
        }
        setRoute(null);
        setRouteError(
          err instanceof NavigationRouteError
            ? err.message
            : "No configured route is available.",
        );
      } finally {
        if (active) {
          setIsLoadingRoute(false);
        }
      }
    });

    return () => {
      active = false;
      controller.abort();
    };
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

  // Department color palette inspired by intuitive wayfinding visual
  const departmentLegend = [
    { label: "Cardiology Center", color: "bg-blue-600", border: "border-blue-400" },
    { label: "General OPD & Consult", color: "bg-amber-400", border: "border-amber-300" },
    { label: "Pediatrics & Family", color: "bg-pink-500", border: "border-pink-300" },
    { label: "Day Surgery & Ortho", color: "bg-emerald-500", border: "border-emerald-300" },
    { label: "Radiology & Pathology", color: "bg-purple-600", border: "border-purple-400" },
    { label: "Emergency Trauma Bay", color: "bg-red-600", border: "border-red-400" },
  ];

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
          <div className="flex items-center gap-3">
            <h1 className="text-3xl font-black text-slate-900 tracking-tight">{t.navTitle}</h1>
            <span className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-teal-50 text-teal-800 border border-teal-200 text-xs font-bold font-mono">
              <span className="w-2 h-2 rounded-full bg-teal-500 animate-pulse" />
              <span>3D Axonometric Wayfinding</span>
            </span>
          </div>
          <p className="text-base text-slate-600 mt-1">{t.navSubtitle}</p>
        </div>

        {/* Read aloud action */}
        {route && (
          <button
            type="button"
            onClick={handleReadAloud}
            className={`flex items-center gap-2 px-5 py-3 rounded-xl font-bold text-sm shadow-xs vc-pressable min-h-[50px] ${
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
                    {loc.name} · {loc.floor_name}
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
                    {loc.name} · {loc.floor_name}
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

          {/* Route status / error / turn-by-turn steps */}
          {isLoadingRoute && (
            <div
              role="status"
              className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-sm font-semibold text-slate-700"
            >
              Finding configured route…
            </div>
          )}

          {!isLoadingRoute && routeError && (
            <div
              role="alert"
              className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-sm font-semibold text-amber-900"
            >
              {routeError}
            </div>
          )}

          {route && (
            <div className="space-y-4 pt-4 border-t border-slate-200">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                  <Footprints className="w-4 h-4 text-teal-700" />
                  <span>{t.totalDistance}</span>
                </span>
                <span className="text-xl font-black text-teal-900 font-mono">
                  ~{route.total_distance_meters} meters ({Math.ceil(route.total_distance_meters / 35)} min walk)
                </span>
              </div>

              <div className="space-y-2.5 max-h-56 overflow-y-auto pr-1">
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
                      <div>
                        <span>{step.location_name}</span>
                        <span className="block text-xs text-slate-400 font-normal">
                          {step.floor_name} {step.distance_from_previous_meters > 0 && `· +${step.distance_from_previous_meters}m`}
                        </span>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          )}

          {/* Department Legend */}
          <div className="pt-4 border-t border-slate-200">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-400 block mb-2">
              Department Legend
            </span>
            <div className="grid grid-cols-2 gap-2">
              {departmentLegend.map((item, idx) => (
                <div key={idx} className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <span className={`w-3 h-3 rounded-md shrink-0 ${item.color} ${item.border} border`} />
                  <span className="truncate">{item.label}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* 3D Isometric Architectural Campus Map Column */}
        <div className="lg:col-span-7 bg-white p-4 sm:p-6 rounded-2xl border border-slate-200 shadow-md space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-1">
            <div className="flex items-center gap-2">
              <Navigation className="w-4 h-4 text-teal-700" />
              <span className="text-xs font-bold uppercase tracking-wider text-teal-900">
                Hospital Wayfinding System · Isometric 2.5D View
              </span>
            </div>

            {/* Floor Level Selector (Inspired by Level 0 / 1 Pill Switcher) */}
            <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-xl border border-slate-200 self-start sm:self-auto">
              <button
                type="button"
                onClick={() => setActiveFloor(0)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold vc-pressable flex items-center gap-1.5 ${
                  activeFloor === 0
                    ? "bg-teal-800 text-white shadow-xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Layers className="w-3.5 h-3.5" />
                <span>Level 0 · Ground</span>
              </button>
              <button
                type="button"
                onClick={() => setActiveFloor(1)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold vc-pressable flex items-center gap-1.5 ${
                  activeFloor === 1
                    ? "bg-teal-800 text-white shadow-xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Layers className="w-3.5 h-3.5" />
                <span>Level 1 · Specialty</span>
              </button>
            </div>
          </div>

          {/* Isometric Architectural Canvas */}
          <div className="relative w-full aspect-16/10 rounded-2xl overflow-hidden bg-slate-100/90 border border-slate-300 shadow-inner">
            {/* Zoom Controls Overlay */}
            <div className="absolute bottom-4 right-4 z-20 flex flex-col gap-1.5 bg-white/90 backdrop-blur-md p-1.5 rounded-xl border border-slate-300 shadow-md">
              <button
                type="button"
                onClick={() => setZoomLevel((z) => Math.min(1.4, z + 0.15))}
                className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-700 hover:bg-slate-100 font-bold"
                title="Zoom In"
              >
                <Plus className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() => setZoomLevel((z) => Math.max(0.8, z - 0.15))}
                className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-700 hover:bg-slate-100 font-bold"
                title="Zoom Out"
              >
                <Minus className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() => setZoomLevel(1)}
                className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-700 hover:bg-slate-100 font-bold"
                title="Reset View"
              >
                <RotateCcw className="w-3.5 h-3.5" />
              </button>
            </div>

            <svg
              viewBox="0 0 920 620"
              className="w-full h-full select-none transition-transform duration-300"
              style={{
                transform: `scale(${zoomLevel})`,
                transformOrigin: "center center",
                background: "linear-gradient(135deg, #f8fafc 0%, #e2e8f0 100%)",
              }}
            >
              <defs>
                {/* Isometric Grid Pattern */}
                <pattern id="iso-cad-grid" width="40" height="40" patternUnits="userSpaceOnUse">
                  <path d="M 40 0 L 0 0 0 40" fill="none" stroke="#cbd5e1" strokeWidth="0.75" opacity="0.6" />
                </pattern>

                {/* Drop shadow for 3D extrusion */}
                <filter id="building-3d-shadow" x="-10%" y="-10%" width="130%" height="130%">
                  <feDropShadow dx="0" dy="12" stdDeviation="8" floodColor="#0f172a" floodOpacity="0.16" />
                </filter>

                {/* Neon route line gradient */}
                <linearGradient id="neon-route-glow" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor="#00f2fe" />
                  <stop offset="50%" stopColor="#2563eb" />
                  <stop offset="100%" stopColor="#10b981" />
                </linearGradient>
              </defs>

              {/* Background Architectural CAD Grid */}
              <rect width="920" height="620" fill="url(#iso-cad-grid)" />

              {/* Campus Walkways & Outer Boundary */}
              <path
                d="M 60 120 L 860 120 L 860 540 L 60 540 Z"
                fill="#f1f5f9"
                stroke="#94a3b8"
                strokeWidth="2"
                strokeDasharray="6 4"
              />

              {/* ISOMETRIC 3D BUILDING BLOCKS WITH AXONOMETRIC EXTRUSIONS */}
              {/* Group filter: Drop shadow gives elevation */}
              <g filter="url(#building-3d-shadow)">

                {/* Block 1: Main Entrance & Reception (Deep Slate / Neutral Hub) */}
                <g>
                  {/* Front Extrusion Face */}
                  <polygon points="100,480 320,480 320,500 100,500" fill="#cbd5e1" />
                  {/* Right Extrusion Face */}
                  <polygon points="320,380 340,360 340,380 320,500" fill="#94a3b8" />
                  {/* Top Roof Face */}
                  <polygon points="100,380 320,380 340,360 120,360" fill="#f8fafc" stroke="#64748b" strokeWidth="2" />
                  <text x="210" y="375" fill="#334155" fontSize="11" fontWeight="bold" textAnchor="middle">
                    MAIN ENTRANCE · LOBBY
                  </text>
                </g>

                {/* Block 2: General OPD Wing (Amber / Warm Yellow Zone) */}
                <g>
                  <polygon points="130,340 330,340 330,360 130,360" fill="#d97706" />
                  <polygon points="330,220 350,200 350,220 330,360" fill="#b45309" />
                  <polygon points="130,220 330,220 350,200 150,200" fill="#fbbf24" stroke="#d97706" strokeWidth="2" />
                  <text x="235" y="215" fill="#78350f" fontSize="12" fontWeight="black" textAnchor="middle">
                    GENERAL OPD & CONSULTING
                  </text>
                </g>

                {/* Block 3: Pediatrics & Family Wing (Coral / Rose Pink Zone) */}
                <g>
                  <polygon points="170,180 350,180 350,195 170,195" fill="#db2777" />
                  <polygon points="350,90 365,75 365,90 350,195" fill="#be185d" />
                  <polygon points="170,90 350,90 365,75 185,75" fill="#f472b6" stroke="#db2777" strokeWidth="2" />
                  <text x="265" y="86" fill="#831843" fontSize="11" fontWeight="black" textAnchor="middle">
                    PEDIATRICS & WOMEN&apos;S CARE
                  </text>
                </g>

                {/* Block 4: Cardiology & Heart Center (Vibrant Royal Blue Zone) */}
                <g>
                  <polygon points="380,320 620,320 620,340 380,340" fill="#1d4ed8" />
                  <polygon points="620,180 645,155 645,175 620,340" fill="#1e40af" />
                  <polygon points="380,180 620,180 645,155 405,155" fill="#3b82f6" stroke="#1d4ed8" strokeWidth="2" />
                  <text x="505" y="174" fill="#ffffff" fontSize="13" fontWeight="black" textAnchor="middle">
                    CARDIAC CARE & CATH LAB
                  </text>
                </g>

                {/* Block 5: Day Surgery & Inpatient Wing (Vivid Emerald Green Zone) */}
                <g>
                  <polygon points="380,480 600,480 600,500 380,500" fill="#047857" />
                  <polygon points="600,360 620,340 620,360 600,500" fill="#065f46" />
                  <polygon points="380,360 600,360 620,340 400,340" fill="#10b981" stroke="#047857" strokeWidth="2" />
                  <text x="495" y="355" fill="#ffffff" fontSize="12" fontWeight="black" textAnchor="middle">
                    DAY SURGERY & ORTHOPEDICS
                  </text>
                </g>

                {/* Block 6: Radiology, MRI & Diagnostics (Deep Purple Zone) */}
                <g>
                  <polygon points="660,330 830,330 830,350 660,350" fill="#6d28d9" />
                  <polygon points="830,190 850,170 850,190 830,350" fill="#5b21b6" />
                  <polygon points="660,190 830,190 850,170 680,170" fill="#8b5cf6" stroke="#6d28d9" strokeWidth="2" />
                  <text x="750" y="185" fill="#ffffff" fontSize="12" fontWeight="black" textAnchor="middle">
                    RADIOLOGY & NUCLEAR LAB
                  </text>
                </g>

                {/* Block 7: Emergency & Trauma Bay (Ruby Red Zone) */}
                <g>
                  <polygon points="650,490 830,490 830,510 650,510" fill="#b91c1c" />
                  <polygon points="830,370 850,350 850,370 830,510" fill="#991b1b" />
                  <polygon points="650,370 830,370 850,350 670,350" fill="#ef4444" stroke="#b91c1c" strokeWidth="2" />
                  <text x="745" y="365" fill="#ffffff" fontSize="13" fontWeight="black" textAnchor="middle">
                    EMERGENCY TRAUMA BAY 24/7
                  </text>
                </g>
              </g>

              {/* Wayfinding Route Corridor: Illuminated Glowing Ribbon */}
              {route && originLocation && destLocation && originLocation !== destLocation && (
                <g>
                  {/* Outer Route Glow Ribbon */}
                  <path
                    d={`M ${originLocation.x} ${originLocation.y} Q ${(originLocation.x + destLocation.x) / 2} ${(originLocation.y + destLocation.y) / 2 - (accessibleOnly ? 40 : -30)} ${destLocation.x} ${destLocation.y}`}
                    fill="none"
                    stroke="#38bdf8"
                    strokeWidth="12"
                    strokeLinecap="round"
                    opacity="0.35"
                    className="animate-pulse"
                  />

                  {/* Core Neon Path */}
                  <path
                    d={`M ${originLocation.x} ${originLocation.y} Q ${(originLocation.x + destLocation.x) / 2} ${(originLocation.y + destLocation.y) / 2 - (accessibleOnly ? 40 : -30)} ${destLocation.x} ${destLocation.y}`}
                    fill="none"
                    stroke="url(#neon-route-glow)"
                    strokeWidth="6"
                    strokeDasharray="12 8"
                    strokeLinecap="round"
                  />

                  {/* Destination Beacon Target Ping */}
                  <circle
                    cx={destLocation.x}
                    cy={destLocation.y}
                    r="16"
                    fill="#10b981"
                    opacity="0.4"
                    className="animate-ping"
                  />
                  <circle
                    cx={destLocation.x}
                    cy={destLocation.y}
                    r="8"
                    fill="#10b981"
                    stroke="#ffffff"
                    strokeWidth="2.5"
                  />
                </g>
              )}

              {/* Location Waypoint Pins */}
              {locations.map((loc) => {
                const isOrigin = loc.location_id === originId;
                const isDest = loc.location_id === destId;

                let pinColor = "#0f766e";
                if (loc.kind === "emergency") pinColor = "#dc2626";
                if (isOrigin) pinColor = "#0284c7";
                if (isDest) pinColor = "#10b981";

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
                    className="cursor-pointer transition-transform hover:scale-125"
                  >
                    {/* Ring highlight if selected */}
                    {(isOrigin || isDest) && (
                      <circle
                        cx={loc.x}
                        cy={loc.y}
                        r="20"
                        fill={pinColor}
                        opacity="0.25"
                        className="animate-ping"
                      />
                    )}

                    <circle
                      cx={loc.x}
                      cy={loc.y}
                      r="10"
                      fill={pinColor}
                      stroke="#ffffff"
                      strokeWidth="2.5"
                      className="shadow-md"
                    />

                    {/* Pin Label Badge */}
                    <rect
                      x={loc.x - 45}
                      y={loc.y - 28}
                      width="90"
                      height="18"
                      rx="9"
                      fill="#0f172a"
                      opacity="0.88"
                    />
                    <text
                      x={loc.x}
                      y={loc.y - 16}
                      fill="#ffffff"
                      fontSize="9"
                      fontWeight="bold"
                      textAnchor="middle"
                      className="font-sans"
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

      <FloorGuide3D
        floors={Array.from(
          locations.reduce((acc, loc) => {
            const key = loc.floor_name || "Main Level";
            const list = acc.get(key) ?? [];
            list.push({ name: loc.name, kind: loc.kind });
            acc.set(key, list);
            return acc;
          }, new Map<string, Array<{ name: string; kind?: string }>>()),
        ).map(([floorName, rooms]) => ({ floorName, rooms }))}
        destinationLabel={initialDestinationName}
      />
    </section>
  );
}
