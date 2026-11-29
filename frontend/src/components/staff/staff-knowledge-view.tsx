"use client";

import { useState } from "react";

type KnowledgeArticle = {
  id: string;
  title: string;
  locale: "en-IN" | "hi-IN" | "gu-IN";
  source_label: string;
  effective_from: string;
  effective_to: string;
  status: "approved" | "draft" | "stale";
};

export function StaffKnowledgeView() {
  const [articles, setArticles] = useState<KnowledgeArticle[]>([
    {
      id: "kd-1",
      title: "Outpatient Department Operating Hours & Sunday Schedules",
      locale: "en-IN",
      source_label: "Hospital Operational Policy v2.4 (Section 3.1)",
      effective_from: "2026-01-01",
      effective_to: "2026-12-31",
      status: "approved",
    },
    {
      id: "kd-2",
      title: "Wheelchair Accessibility & Attendant Escort Protocol",
      locale: "en-IN",
      source_label: "Patient Transport & Inclusivity Charter 2026",
      effective_from: "2026-01-01",
      effective_to: "2026-12-31",
      status: "approved",
    },
    {
      id: "kd-3",
      title: "હોસ્પિટલ લેબોરેટરી અને બ્લડ સેમ્પલ કલેક્શન ગાઇડલાઇન",
      locale: "gu-IN",
      source_label: "Laboratory SOP Gujarati v1.2",
      effective_from: "2026-06-01",
      effective_to: "2026-12-31",
      status: "draft",
    },
  ]);

  const handleToggleApprove = (id: string) => {
    setArticles((prev) =>
      prev.map((a) =>
        a.id === id
          ? { ...a, status: a.status === "approved" ? "draft" : "approved" }
          : a,
      ),
    );
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">Approved Knowledge & FAQs</h1>
          <p className="text-sm text-slate-500">
            Tenant-scoped knowledge retrieval documents. The LLM retrieves ONLY from active approved records.
          </p>
          <div className="mt-2 inline-flex items-center gap-2 px-3 py-1 rounded-full bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-600">
            <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse" />
            <span>Roadmap Status: RAG Knowledge base management endpoint deferred in Backend Stage 2 · Interactive client preview active</span>
          </div>
        </div>
      </div>

      {/* Articles Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3.5 px-6">Document Title</th>
                <th className="py-3.5 px-6">Language</th>
                <th className="py-3.5 px-6">Source Reference</th>
                <th className="py-3.5 px-6">Effective Window</th>
                <th className="py-3.5 px-6">Status</th>
                <th className="py-3.5 px-6 text-right">Approval Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-sm">
              {articles.map((art) => (
                <tr key={art.id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="py-4 px-6 font-bold text-slate-900">{art.title}</td>
                  <td className="py-4 px-6">
                    <span className="px-2.5 py-0.5 rounded-md bg-slate-100 text-slate-800 font-mono text-xs font-bold">
                      {art.locale}
                    </span>
                  </td>
                  <td className="py-4 px-6 text-slate-600 text-xs font-semibold">{art.source_label}</td>
                  <td className="py-4 px-6 text-xs text-slate-500 font-mono">
                    {art.effective_from} to {art.effective_to}
                  </td>
                  <td className="py-4 px-6">
                    <span
                      className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-bold ${
                        art.status === "approved"
                          ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                          : "bg-amber-50 text-amber-800 border border-amber-200"
                      }`}
                    >
                      {art.status}
                    </span>
                  </td>
                  <td className="py-4 px-6 text-right">
                    <button
                      onClick={() => handleToggleApprove(art.id)}
                      className={`px-3 py-1.5 rounded-lg font-bold text-xs border transition-colors ${
                        art.status === "approved"
                          ? "border-slate-300 text-slate-600 hover:bg-slate-100"
                          : "border-teal-300 bg-teal-50 text-teal-800 hover:bg-teal-100"
                      }`}
                    >
                      {art.status === "approved" ? "Unapprove" : "Approve & Version ✓"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
