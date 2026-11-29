"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Building2, Calendar, CheckCircle2, Search, User } from "lucide-react";
import { type Department, type Doctor } from "@/lib/directory";
import { TRANSLATIONS } from "@/lib/i18n";
import { animatePageEntrance, animateStaggerCards } from "@/lib/motion";
import { type VoiceLanguage } from "@/lib/voice";

interface DoctorDirectoryViewProps {
  doctors: Doctor[];
  departments: Department[];
  language: VoiceLanguage;
  onSelectDoctorToBook: (doctor: Doctor) => void;
  onBack: () => void;
}

export function DoctorDirectoryView({
  doctors,
  departments,
  language,
  onSelectDoctorToBook,
  onBack,
}: DoctorDirectoryViewProps) {
  const t = TRANSLATIONS[language];
  const containerRef = useRef<HTMLDivElement>(null);
  const [selectedDeptId, setSelectedDeptId] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
      animateStaggerCards(".doctor-card", containerRef.current);
    }
  }, [selectedDeptId]);

  const filteredDoctors = doctors.filter((doc) => {
    const matchesDept = selectedDeptId === "all" || doc.department_id === selectedDeptId;
    const matchesSearch =
      doc.display_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      doc.specialty.toLowerCase().includes(searchQuery.toLowerCase()) ||
      doc.department_name.toLowerCase().includes(searchQuery.toLowerCase());
    return matchesDept && matchesSearch;
  });

  return (
    <section ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header & Back */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <button
            onClick={onBack}
            className="inline-flex items-center gap-2 text-sm font-bold text-teal-800 hover:text-teal-950 mb-2 transition-colors py-1.5 px-3 -ml-2 rounded-xl hover:bg-teal-50"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t.backToHome}</span>
          </button>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">{t.doctorsTitle}</h1>
          <p className="text-base text-slate-600 mt-1">{t.doctorsSubtitle}</p>
        </div>

        {/* Search Input */}
        <div className="w-full sm:w-80 relative">
          <label htmlFor="doctor-search-input" className="sr-only">
            Search physician or specialty
          </label>
          <Search className="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            id="doctor-search-input"
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search physician or specialty…"
            className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-300 bg-white text-slate-800 font-medium placeholder-slate-400 focus:outline-hidden focus:ring-2 focus:ring-teal-600 min-h-[50px]"
          />
        </div>
      </div>

      {/* Department Filter Chips */}
      <div className="flex items-center gap-2 overflow-x-auto pb-2 scrollbar-none">
        <button
          onClick={() => setSelectedDeptId("all")}
          className={`px-4 py-2.5 rounded-full text-sm font-bold whitespace-nowrap transition-all min-h-[44px] ${
            selectedDeptId === "all"
              ? "bg-teal-800 text-white shadow-xs"
              : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
          aria-pressed={selectedDeptId === "all"}
        >
          {t.allDepartments}
        </button>
        {departments.map((dept) => {
          const active = selectedDeptId === dept.department_id;
          return (
            <button
              key={dept.department_id}
              onClick={() => setSelectedDeptId(dept.department_id)}
              className={`px-4 py-2.5 rounded-full text-sm font-bold whitespace-nowrap transition-all min-h-[44px] ${
                active
                  ? "bg-teal-800 text-white shadow-xs"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
              aria-pressed={active}
            >
              {dept.name}
            </button>
          );
        })}
      </div>

      {/* Doctor Grid */}
      <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
        {filteredDoctors.map((doc) => {
          return (
            <article
              key={doc.doctor_id}
              className="doctor-card flex flex-col justify-between p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs hover:shadow-md hover:border-teal-400/40 transition-all relative overflow-hidden group"
            >
              <div>
                <div className="flex items-start justify-between gap-3 mb-4">
                  <div className="flex items-center gap-3">
                    <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-teal-50 text-teal-800 border border-teal-200">
                      <User className="w-7 h-7 stroke-[2]" />
                    </div>
                    <div>
                      <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md bg-teal-50 text-teal-800 border border-teal-200/60 mb-1">
                        <Building2 className="w-3 h-3 text-teal-600" />
                        <span>{doc.department_name}</span>
                      </span>
                      <h2 className="text-xl font-bold text-slate-900 group-hover:text-teal-900 transition-colors">
                        {doc.display_name}
                      </h2>
                    </div>
                  </div>
                </div>

                <div className="space-y-2 mb-6">
                  <p className="text-sm font-bold text-teal-700 flex items-center gap-1.5">
                    <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                    <span>{doc.specialty}</span>
                  </p>
                  {doc.room_number && (
                    <p className="text-xs font-bold text-slate-700 bg-slate-100 px-2.5 py-1 rounded-lg inline-block">
                      {doc.room_number}
                      {doc.floor_number ? ` · ${doc.floor_number}` : ""}
                      {doc.wing ? ` · ${doc.wing}` : ""}
                    </p>
                  )}
                  <p className="text-sm text-slate-600 leading-relaxed line-clamp-3">
                    {doc.profile_summary}
                  </p>
                </div>
              </div>

              {/* Action Button */}
              <button
                type="button"
                onClick={() => onSelectDoctorToBook(doc)}
                className="w-full flex items-center justify-center gap-2 py-3.5 px-4 rounded-xl bg-teal-700 hover:bg-teal-800 active:scale-[0.98] text-white font-bold text-base shadow-xs transition-all min-h-[52px]"
              >
                <Calendar className="w-4 h-4 stroke-[2.2]" />
                <span>{t.bookWithDoctor}</span>
              </button>
            </article>
          );
        })}
      </div>

      {filteredDoctors.length === 0 && (
        <div className="p-12 text-center rounded-2xl bg-slate-50 border border-slate-200">
          <p className="text-lg font-bold text-slate-700">No doctors found matching this specialty or query.</p>
          <button
            onClick={() => {
              setSelectedDeptId("all");
              setSearchQuery("");
            }}
            className="mt-4 px-4 py-2 text-sm font-bold text-teal-800 underline"
          >
            Reset Filters
          </button>
        </div>
      )}
    </section>
  );
}
