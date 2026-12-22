"use client";

import { use, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { Boxes, TrendingUp } from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { fetchInventoryProductDetail, type InventoryProductSummary } from "@/lib/inventory-api";

function InventoryProductDetailInner({ productId }: { productId: string }) {
  const workspace = useContext(StaffWorkspaceContext);
  const hospitalId = workspace?.hospitalId ?? "";
  const [product, setProduct] = useState<InventoryProductSummary | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!hospitalId) return;
    let cancelled = false;
    void fetchInventoryProductDetail(hospitalId, productId)
      .then((res) => {
        if (!cancelled) setProduct(res);
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : "Could not load product detail.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId, productId]);

  if (!workspace?.hospitalId) return null;

  return (
    <div className="space-y-6">
      <Link href="/staff/inventory" className="text-xs font-semibold text-[#0E5888] hover:underline">
        ← Back to Inventory Workspace
      </Link>
      {errorMsg && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">{errorMsg}</div>}
      {product && (
        <div className="space-y-6">
          <header className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
                <Boxes className="h-5 w-5 text-[#0E5888]" />
                {product.product_name}
              </h1>
              <p className="text-xs text-slate-500 font-mono mt-0.5">
                SKU: {product.sku} · Barcode: {product.barcode ?? "N/A"} · {product.formulation} {product.strength ?? ""}{product.strength_unit ?? ""}
              </p>
            </div>
            <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold uppercase text-slate-800">
              {product.stock_status.replaceAll("_", " ")}
            </span>
          </header>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              ["Physical On-Hand", `${product.physical_quantity} ${product.base_unit}`],
              ["Reserved", `${product.reserved_quantity} ${product.base_unit}`],
              ["Available", `${product.available_quantity} ${product.base_unit}`],
              ["Quarantined / Recalled", `${product.quarantined_quantity} / ${product.recalled_quantity}`],
            ].map(([label, val]) => (
              <div key={label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <div className="text-[11px] font-semibold uppercase text-slate-500">{label}</div>
                <div className="mt-1 text-lg font-bold text-slate-900">{val}</div>
              </div>
            ))}
          </div>

          {product.forecast && (
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-2">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-[#0E5888]" /> Consumption Forecast (Confidence: {product.forecast.confidence})
              </h2>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                <div>7d Dispensed: <strong>{product.forecast.last_7_days}</strong></div>
                <div>30d Dispensed: <strong>{product.forecast.last_30_days}</strong></div>
                <div>Avg Daily (30d): <strong>{product.forecast.avg_daily_30d}</strong></div>
                <div>Est. Days Remaining: <strong>{product.forecast.estimated_days_remaining ?? "N/A"}</strong></div>
              </div>
            </section>
          )}

          <section className="rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="px-5 py-3 border-b border-slate-200 text-sm font-bold text-slate-900">
              Batch &amp; Location Balances (FEFO Order)
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="px-4 py-2.5">Batch</th>
                  <th className="px-4 py-2.5">Expiry</th>
                  <th className="px-4 py-2.5">Location</th>
                  <th className="px-4 py-2.5">Physical</th>
                  <th className="px-4 py-2.5">Reserved</th>
                  <th className="px-4 py-2.5">Available</th>
                  <th className="px-4 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {product.batches.map((b) => (
                  <tr key={b.balance_id}>
                    <td className="px-4 py-2.5 font-mono font-semibold">{b.batch_number}</td>
                    <td className="px-4 py-2.5">{b.expiry_date ?? "N/A"}</td>
                    <td className="px-4 py-2.5">{b.location_name} ({b.location_code})</td>
                    <td className="px-4 py-2.5 font-mono">{b.physical_quantity}</td>
                    <td className="px-4 py-2.5 font-mono">{b.reserved_quantity}</td>
                    <td className="px-4 py-2.5 font-mono font-bold text-[#0E5888]">{b.available_quantity}</td>
                    <td className="px-4 py-2.5 uppercase text-[11px] font-semibold">{b.batch_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </div>
  );
}

export default function InventoryProductDetailPage({ params }: { params: Promise<{ productId: string }> }) {
  const { productId } = use(params);
  return (
    <StaffWorkspace>
      <InventoryProductDetailInner productId={productId} />
    </StaffWorkspace>
  );
}
