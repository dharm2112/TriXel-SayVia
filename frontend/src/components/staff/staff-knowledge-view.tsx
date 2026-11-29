"use client";

import { useEffect, useState } from "react";
import { useStaffWorkspace } from "@/app/staff/staff-workspace";
import { staffApi } from "@/lib/api";
import type { KnowledgeDocumentData } from "@/lib/api/staff.service";

export function StaffKnowledgeView() {
  const { hospitalId, request, hasPermission } = useStaffWorkspace();
  const canManageKnowledge = hasPermission("hospital:settings:manage");

  const [articles, setArticles] = useState<KnowledgeDocumentData[]>([]);
  const [loading, setLoading] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [importUrl, setImportUrl] = useState("");
  const [importLocale, setImportLocale] = useState<"en-IN" | "hi-IN" | "gu-IN">("en-IN");
  const [importing, setImporting] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!hospitalId || !canManageKnowledge) return;
    let active = true;

    void Promise.resolve().then(async () => {
      if (!active) return;
      setLoading(true);
      setErrorMessage(null);
      try {
        const docs = await request<KnowledgeDocumentData[]>(
          "/api/v1/staff/knowledge-documents",
        );
        if (active) setArticles(Array.isArray(docs) ? docs : []);
      } catch (err: unknown) {
        if (active) {
          setArticles([]);
          setErrorMessage(
            err instanceof Error
              ? err.message
              : "Could not load knowledge documents.",
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    });

    return () => {
      active = false;
    };
  }, [hospitalId, canManageKnowledge, request]);

  const handleApprove = async (doc: KnowledgeDocumentData) => {
    if (!hospitalId || !canManageKnowledge) return;
    setUpdatingId(doc.document_id);
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const updated = await staffApi.approveKnowledgeDocument(
        doc.document_id,
        hospitalId,
      );
      setArticles((prev) =>
        prev.map((a) =>
          a.document_id === updated.document_id ? updated : a,
        ),
      );
      setStatusMessage(`Approved "${updated.title}" (v${updated.version}).`);
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not approve document.",
      );
    } finally {
      setUpdatingId(null);
    }
  };

  const handleRevoke = async (doc: KnowledgeDocumentData) => {
    if (!hospitalId || !canManageKnowledge) return;
    setUpdatingId(doc.document_id);
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const updated = await staffApi.revokeKnowledgeDocument(
        doc.document_id,
        hospitalId,
      );
      setArticles((prev) =>
        prev.map((a) =>
          a.document_id === updated.document_id ? updated : a,
        ),
      );
      setStatusMessage(`Revoked "${updated.title}".`);
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not revoke document.",
      );
    } finally {
      setUpdatingId(null);
    }
  };

  const handleImportWebsite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!hospitalId || !canManageKnowledge || !importUrl.trim()) return;
    setImporting(true);
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const result = await staffApi.importKnowledgeFromWebsite(
        importUrl.trim(),
        importLocale,
        hospitalId,
      );
      if (result.documents.length > 0) {
        setArticles((prev) => [...result.documents, ...prev]);
      }
      setImportUrl("");
      setStatusMessage(
        `Imported ${result.created_count} draft(s) from ${result.source_url} (${result.skipped_duplicates} duplicate(s) skipped). Review and approve drafts before publishing.`,
      );
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Could not import hospital website.",
      );
    } finally {
      setImporting(false);
    }
  };

  if (!canManageKnowledge) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-black text-slate-900 tracking-tight">
          Approved Knowledge & FAQs
        </h1>
        <p
          role="alert"
          className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-sm font-semibold text-amber-900"
        >
          Your staff role does not have permission to view or manage hospital knowledge documents.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">
            Approved Knowledge & FAQs
          </h1>
          <p className="text-sm text-slate-500">
            Tenant-scoped knowledge retrieval documents. The assistant retrieves only from active approved records.
          </p>
        </div>
      </div>

      {/* Authorized Website Import (Drafts Only — Requires Staff Approval) */}
      <form
        onSubmit={(e) => void handleImportWebsite(e)}
        className="p-5 rounded-2xl bg-white border border-slate-200 shadow-xs space-y-3"
      >
        <div>
          <h2 className="text-sm font-bold text-slate-900">
            Import from Authorized Hospital Website
          </h2>
          <p className="text-xs text-slate-500">
            Respects robots.txt and access restrictions. Extracted pages are saved as unverified drafts and require staff approval before the assistant can use them.
          </p>
        </div>
        <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-end">
          <div className="flex-1">
            <label
              htmlFor="staff-kb-import-url"
              className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
            >
              Hospital Page URL
            </label>
            <input
              id="staff-kb-import-url"
              type="url"
              required
              value={importUrl}
              onChange={(e) => setImportUrl(e.target.value)}
              placeholder="https://charusathospital.org/"
              className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 text-sm font-medium text-slate-900"
            />
          </div>
          <div>
            <label
              htmlFor="staff-kb-import-locale"
              className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
            >
              Language
            </label>
            <select
              id="staff-kb-import-locale"
              value={importLocale}
              onChange={(e) =>
                setImportLocale(e.target.value as "en-IN" | "hi-IN" | "gu-IN")
              }
              className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold text-slate-900"
            >
              <option value="en-IN">English (en-IN)</option>
              <option value="hi-IN">Hindi (hi-IN)</option>
              <option value="gu-IN">Gujarati (gu-IN)</option>
            </select>
          </div>
          <button
            type="submit"
            disabled={importing || !importUrl.trim()}
            className="px-5 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:bg-slate-300 text-white font-bold text-sm"
          >
            {importing ? "Importing…" : "Collect Drafts"}
          </button>
        </div>
      </form>

      {statusMessage && (
        <div
          role="status"
          className="p-3.5 rounded-xl bg-teal-50 border border-teal-200 text-xs text-teal-900 font-semibold flex items-center justify-between"
        >
          <span>{statusMessage}</span>
          <button
            type="button"
            aria-label="Dismiss status message"
            onClick={() => setStatusMessage(null)}
            className="text-teal-700 hover:text-teal-900 font-bold"
          >
            ✕
          </button>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-900 font-semibold"
        >
          {errorMessage}
        </div>
      )}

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
              {loading ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-slate-400 font-medium">
                    Loading knowledge documents…
                  </td>
                </tr>
              ) : articles.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-slate-400 font-medium">
                    No knowledge documents configured for this hospital.
                  </td>
                </tr>
              ) : (
                articles.map((art) => (
                  <tr key={art.document_id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="py-4 px-6 font-bold text-slate-900">
                      {art.title}{" "}
                      <span className="text-xs font-mono text-slate-400">v{art.version}</span>
                    </td>
                    <td className="py-4 px-6">
                      <span className="px-2.5 py-0.5 rounded-md bg-slate-100 text-slate-800 font-mono text-xs font-bold">
                        {art.locale}
                      </span>
                    </td>
                    <td className="py-4 px-6 text-slate-600 text-xs font-semibold">
                      {art.source_label}
                    </td>
                    <td className="py-4 px-6 text-xs text-slate-500 font-mono">
                      {art.effective_from ? art.effective_from.slice(0, 10) : "—"} to{" "}
                      {art.effective_to ? art.effective_to.slice(0, 10) : "—"}
                    </td>
                    <td className="py-4 px-6">
                      <span
                        className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-bold ${
                          art.status === "approved"
                            ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                            : art.status === "revoked"
                            ? "bg-rose-50 text-rose-800 border border-rose-200"
                            : "bg-amber-50 text-amber-800 border border-amber-200"
                        }`}
                      >
                        {art.status}
                      </span>
                    </td>
                    <td className="py-4 px-6 text-right">
                      {art.status === "approved" ? (
                        <button
                          type="button"
                          disabled={updatingId === art.document_id}
                          onClick={() => void handleRevoke(art)}
                          className="px-3 py-1.5 rounded-lg font-bold text-xs border border-rose-200 text-rose-700 hover:bg-rose-50 disabled:opacity-50"
                        >
                          Revoke
                        </button>
                      ) : art.status === "draft" ? (
                        <button
                          type="button"
                          disabled={updatingId === art.document_id}
                          onClick={() => void handleApprove(art)}
                          className="px-3 py-1.5 rounded-lg font-bold text-xs border border-teal-300 bg-teal-50 text-teal-800 hover:bg-teal-100 disabled:opacity-50"
                        >
                          Approve
                        </button>
                      ) : (
                        <span className="text-xs text-slate-400">—</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
