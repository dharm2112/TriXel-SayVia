"use client";

import { useMemo, useState } from "react";
import { Building2, Compass, Layers, Search } from "lucide-react";

export interface VerifiedFloorItem {
  floorName: string;
  rooms: Array<{
    name: string;
    kind?: string;
    directions?: string;
  }>;
}

interface FloorGuide3DProps {
  floors: VerifiedFloorItem[];
  currentFloorName?: string;
  destinationFloorName?: string;
  destinationLabel?: string;
}

export function FloorGuide3D({
  floors,
  currentFloorName,
  destinationFloorName,
  destinationLabel,
}: FloorGuide3DProps) {
  const [selectedFloor, setSelectedFloor] = useState<string>(
    destinationFloorName || currentFloorName || floors[0]?.floorName || "",
  );
  const [searchQuery, setSearchQuery] = useState("");

  const matchingFloors = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return floors;
    return floors
      .map((f) => ({
        ...f,
        rooms: f.rooms.filter(
          (r) =>
            r.name.toLowerCase().includes(q) ||
            f.floorName.toLowerCase().includes(q),
        ),
      }))
      .filter((f) => f.rooms.length > 0 || f.floorName.toLowerCase().includes(q));
  }, [floors, searchQuery]);

  const activeFloorObj =
    matchingFloors.find((f) => f.floorName === selectedFloor) ?? matchingFloors[0];

  return (
    <section
      aria-label="Hospital Floor Directory"
      className="rounded-2xl border border-[#dce4ee] bg-white p-5 shadow-xs space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-[#2157a8]" aria-hidden="true" />
          <div>
            <h3 className="text-sm font-bold text-[#101e32]">
              Verified Schematic Floor Directory
            </h3>
            <p className="text-xs text-[#526175]">
              Select a floor to inspect verified departments and written directions.
            </p>
          </div>
        </div>

        <div className="relative min-w-[200px] flex-1 max-w-xs">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search department or floor..."
            aria-label="Search department or floor"
            className="w-full rounded-lg border border-[#dce4ee] bg-[#f5f8fc] py-1.5 pl-8 pr-3 text-xs text-[#101e32] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2157a8]"
          />
        </div>
      </div>

      {floors.length === 0 ? (
        <p className="rounded-xl border border-dashed border-[#dce4ee] bg-[#f5f8fc] p-4 text-xs text-[#526175]">
          No verified hospital floor directory records are configured yet.
        </p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
          {/* Layered 2.5D Floor Stack */}
          <div className="space-y-2" role="tablist" aria-label="Hospital Floors">
            {matchingFloors.map((floor, idx) => {
              const isSelected = activeFloorObj?.floorName === floor.floorName;
              const isCurrent = currentFloorName === floor.floorName;
              const isDest = destinationFloorName === floor.floorName;
              return (
                <button
                  key={floor.floorName}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => setSelectedFloor(floor.floorName)}
                  className={`w-full rounded-xl border px-3.5 py-3 text-left transition-transform duration-[360ms] ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2157a8] ${
                    isSelected
                      ? "border-[#2157a8] bg-[#e8f0fc] shadow-xs -translate-y-0.5"
                      : "border-[#dce4ee] bg-[#f5f8fc] hover:bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-[#101e32]">
                      {floor.floorName}
                    </span>
                    <span className="font-mono text-[10px] text-[#526175]">
                      L{idx + 1}
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {isCurrent && (
                      <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-semibold text-slate-800">
                        You are here
                      </span>
                    )}
                    {isDest && (
                      <span className="rounded bg-[#2157a8] px-1.5 py-0.5 text-[10px] font-semibold text-white">
                        Destination{destinationLabel ? `: ${destinationLabel}` : ""}
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Written Directions & Verified Rooms */}
          <div className="rounded-xl border border-[#dce4ee] bg-[#f5f8fc] p-4 space-y-3">
            {activeFloorObj ? (
              <>
                <div className="flex items-center justify-between gap-2 border-b border-[#dce4ee] pb-2">
                  <div className="flex items-center gap-2">
                    <Building2 className="h-4 w-4 text-[#2157a8]" aria-hidden="true" />
                    <h4 className="text-xs font-bold uppercase tracking-wider text-[#101e32]">
                      {activeFloorObj.floorName}
                    </h4>
                  </div>
                  <span className="text-[11px] text-[#526175]">
                    {activeFloorObj.rooms.length} verified location(s)
                  </span>
                </div>

                <ul className="space-y-2">
                  {activeFloorObj.rooms.map((room) => (
                    <li
                      key={room.name}
                      className="rounded-lg border border-[#dce4ee] bg-white p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <strong className="text-[#101e32]">{room.name}</strong>
                        {room.kind && (
                          <span className="rounded bg-[#f5f8fc] px-2 py-0.5 text-[10px] font-medium uppercase text-[#526175]">
                            {room.kind}
                          </span>
                        )}
                      </div>
                      {room.directions && (
                        <p className="mt-1 flex items-start gap-1.5 text-[#526175]">
                          <Compass className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#2157a8]" aria-hidden="true" />
                          <span>{room.directions}</span>
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="text-xs text-[#526175]">No matching locations on this floor.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
