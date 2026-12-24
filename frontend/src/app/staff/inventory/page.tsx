"use client";

import { useCallback, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import {
  AlertTriangle,
  Boxes,
  CheckCircle2,
  ClipboardList,
  MapPin,
  MessageSquare,
  Mic,
  PackagePlus,
  RefreshCw,
  Search,
  ShieldAlert,
  Truck,
} from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { InventoryOperationsPanel } from "@/components/inventory/InventoryOperationsPanel";
import {
  approvePurchaseOrder,
  createInventoryLocation,
  createInventoryProduct,
  createInventorySupplier,
  createPurchaseOrder,
  fetchAdjustments,
  fetchCutoverReadiness,
  fetchInventoryDashboard,
  fetchInventoryLocations,
  fetchInventorySuppliers,
  fetchLedgerReconciliation,
  fetchMovements,
  fetchPurchaseOrders,
  fetchRecalls,
  fetchReservations,
  fetchStockCounts,
  fetchTransfers,
  issueBatchRecall,
  lookupInventoryBarcode,
  queryInventoryVoice,
  receivePurchaseOrderGoods,
  updateInventoryConfig,
  type InventoryDashboardData,
  type InventoryLocationRecord,
  type InventorySupplierRecord,
  type PurchaseOrderRecord,
} from "@/lib/inventory-api";
import { connectQueueWebSocket, fetchStaffWsTicket } from "@/lib/queue-api";

type TabKey = "overview" | "products" | "locations" | "procurement" | "operations" | "reservations" | "reconciliation";

function InventoryWorkspaceInner() {
  const workspace = useContext(StaffWorkspaceContext);
  const hospitalId = workspace?.hospitalId ?? "";

  const [tab, setTab] = useState<TabKey>("overview");
  const [dashboard, setDashboard] = useState<InventoryDashboardData | null>(null);
  const [locations, setLocations] = useState<InventoryLocationRecord[]>([]);
  const [suppliers, setSuppliers] = useState<InventorySupplierRecord[]>([]);
  const [pos, setPos] = useState<PurchaseOrderRecord[]>([]);
  const [counts, setCounts] = useState<Array<Record<string, unknown>>>([]);
  const [adjustments, setAdjustments] = useState<Array<Record<string, unknown>>>([]);
  const [transfers, setTransfers] = useState<Array<Record<string, unknown>>>([]);
  const [recalls, setRecalls] = useState<Array<Record<string, unknown>>>([]);
  const [reservations, setReservations] = useState<Array<Record<string, unknown>>>([]);
  const [movements, setMovements] = useState<Array<Record<string, unknown>>>([]);
  const [cutover, setCutover] = useState<{
    ready_for_activation: boolean;
    safe_for_deactivation: boolean;
    blockers: string[];
    warnings: string[];
    inventory_enabled: boolean;
    require_barcode_on_dispense: boolean;
    metrics: {
      active_products: number;
      verified_mapped_products: number;
      active_dispensable_locations: number;
      active_reservations: number;
      open_pharmacy_orders: number;
      missing_expiry_batches: number;
      ledger_consistent: boolean;
    };
  } | null>(null);
  const [listening, setListening] = useState(false);
  const [searchQ, setSearchQ] = useState("");
  const [barcodeInput, setBarcodeInput] = useState("");
  const [barcodeResult, setBarcodeResult] = useState<string | null>(null);
  const [recon, setRecon] = useState<{ balances_checked: number; consistent: boolean; discrepancies: Array<Record<string, unknown>> } | null>(null);

  const [voiceText, setVoiceText] = useState("");
  const [voiceLang, setVoiceLang] = useState("en-IN");
  const [voiceReply, setVoiceReply] = useState<string | null>(null);

  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Forms
  const [locCode, setLocCode] = useState("");
  const [locName, setLocName] = useState("");
  const [locType, setLocType] = useState("main_pharmacy");

  const [sku, setSku] = useState("");
  const [prodName, setProdName] = useState("");
  const [prodBarcode, setProdBarcode] = useState("");
  const [prodThreshold, setProdThreshold] = useState("20");
  const [prodCatalogId, setProdCatalogId] = useState("");

  const [supCode, setSupCode] = useState("");
  const [supName, setSupName] = useState("");
  const [supLead, setSupLead] = useState("3");

  const [poSupId, setPoSupId] = useState("");
  const [poProdId, setPoProdId] = useState("");
  const [poQty, setPoQty] = useState("100");

  const [recBatchNo, setRecBatchNo] = useState("");
  const [recExpiry, setRecExpiry] = useState("2028-06-30");
  const [recQty, setRecQty] = useState("50");
  const [recLocId, setRecLocId] = useState("");

  const refreshAll = useCallback(async () => {
    if (!hospitalId) return;
    setErrorMsg(null);
    try {
      const [d, locs, sups, poList, cnts, adjs, trs, rcls, ress, movs, cut] = await Promise.all([
        fetchInventoryDashboard(hospitalId),
        fetchInventoryLocations(hospitalId),
        fetchInventorySuppliers(hospitalId).catch(() => []),
        fetchPurchaseOrders(hospitalId).catch(() => []),
        fetchStockCounts(hospitalId).catch(() => []),
        fetchAdjustments(hospitalId).catch(() => []),
        fetchTransfers(hospitalId).catch(() => []),
        fetchRecalls(hospitalId).catch(() => []),
        fetchReservations(hospitalId).catch(() => []),
        fetchMovements(hospitalId, undefined, 100).catch(() => []),
        fetchCutoverReadiness(hospitalId).catch(() => null),
      ]);
      setDashboard(d);
      setLocations(locs);
      setSuppliers(sups);
      setPos(poList);
      setCounts(cnts);
      setAdjustments(adjs);
      setTransfers(trs);
      setRecalls(rcls);
      setReservations(ress);
      setMovements(movs);
      setCutover(cut);
      if (!recLocId && locs.length > 0) setRecLocId(locs[0].location_id);
      if (!poSupId && sups.length > 0) setPoSupId(sups[0].supplier_id);
      if (!poProdId && d.products.length > 0) setPoProdId(d.products[0].product_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load inventory workspace.");
    }
  }, [hospitalId, poProdId, poSupId, recLocId]);

  useEffect(() => {
    if (!hospitalId) return;
    let cancelled = false;
    void Promise.all([
      fetchInventoryDashboard(hospitalId),
      fetchInventoryLocations(hospitalId),
      fetchInventorySuppliers(hospitalId).catch(() => []),
      fetchPurchaseOrders(hospitalId).catch(() => []),
      fetchStockCounts(hospitalId).catch(() => []),
      fetchAdjustments(hospitalId).catch(() => []),
      fetchTransfers(hospitalId).catch(() => []),
      fetchRecalls(hospitalId).catch(() => []),
      fetchReservations(hospitalId).catch(() => []),
      fetchMovements(hospitalId, undefined, 100).catch(() => []),
      fetchCutoverReadiness(hospitalId).catch(() => null),
    ])
      .then(([d, locs, sups, poList, cnts, adjs, trs, rcls, ress, movs, cut]) => {
        if (cancelled) return;
        setDashboard(d);
        setLocations(locs);
        setSuppliers(sups);
        setPos(poList);
        setCounts(cnts);
        setAdjustments(adjs);
        setTransfers(trs);
        setRecalls(rcls);
        setReservations(ress);
        setMovements(movs);
        setCutover(cut);
        if (locs.length > 0) setRecLocId((prev) => prev || locs[0].location_id);
        if (sups.length > 0) setPoSupId((prev) => prev || sups[0].supplier_id);
        if (d.products.length > 0) setPoProdId((prev) => prev || d.products[0].product_id);
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : "Could not load inventory workspace.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId]);

  useEffect(() => {
    if (!hospitalId) return;
    let fallbackTimer: ReturnType<typeof setInterval> | null = null;
    const stopWs = connectQueueWebSocket(() => {}, {
      hospitalId,
      getWsTicket: () => fetchStaffWsTicket(hospitalId),
      onAnyEvent: (ev) => {
        const evt = typeof ev.event === "string" ? ev.event : "";
        if (evt.startsWith("inventory.") || evt.startsWith("pharmacy.")) {
          void refreshAll();
        }
      },
      onReconnect: () => {
        void refreshAll();
      },
      onStatusChange: (status) => {
        if (status === "polling" && !fallbackTimer) {
          fallbackTimer = setInterval(() => void refreshAll(), 25000);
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
  }, [hospitalId, refreshAll]);

  if (!workspace?.hospitalId) return null;

  const handleToggleModule = async () => {
    if (!dashboard) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await updateInventoryConfig(hospitalId, {
        inventory_enabled: !dashboard.inventory_enabled,
        enforce_strict_mapping: dashboard.enforce_strict_mapping,
      });
      await refreshAll();
      setNotice(`Inventory module ${!dashboard.inventory_enabled ? "enabled" : "disabled"}.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update inventory configuration.");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateLocation = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      await createInventoryLocation(hospitalId, { code: locCode, name: locName, location_type: locType });
      setLocCode("");
      setLocName("");
      await refreshAll();
      setNotice("Storage location created.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not create location.");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      await createInventoryProduct(hospitalId, {
        sku,
        product_name: prodName,
        barcode: prodBarcode || null,
        reorder_threshold: prodThreshold,
        medication_catalog_id: prodCatalogId.trim() || null,
        mapping_verified: Boolean(prodCatalogId.trim()),
      });
      setSku("");
      setProdName("");
      setProdBarcode("");
      setProdCatalogId("");
      await refreshAll();
      setNotice("Inventory product created.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not create product.");
    } finally {
      setBusy(false);
    }
  };

  const handleBarcodeLookup = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    try {
      const res = await lookupInventoryBarcode(hospitalId, barcodeInput);
      setBarcodeResult(`${res.product.product_name} (${res.product.sku}) — Available: ${res.product.available_quantity} ${res.product.base_unit}`);
    } catch (err) {
      setBarcodeResult(null);
      setErrorMsg(err instanceof Error ? err.message : "Barcode not found.");
    }
  };

  const handleCreateSupplier = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      await createInventorySupplier(hospitalId, {
        supplier_code: supCode,
        name: supName,
        lead_time_days: Number(supLead || "3"),
      });
      setSupCode("");
      setSupName("");
      await refreshAll();
      setNotice("Supplier added.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not add supplier.");
    } finally {
      setBusy(false);
    }
  };

  const handleCreatePo = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!poSupId || !poProdId) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await createPurchaseOrder(hospitalId, {
        supplier_id: poSupId,
        items: [{ product_id: poProdId, ordered_quantity: poQty }],
        submit_immediately: true,
      });
      await refreshAll();
      setNotice("Purchase order created.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not create purchase order.");
    } finally {
      setBusy(false);
    }
  };

  const handleApprovePo = async (poId: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await approvePurchaseOrder(hospitalId, poId);
      await refreshAll();
      setNotice("Purchase order approved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not approve PO.");
    } finally {
      setBusy(false);
    }
  };

  const handleReceivePo = async (po: PurchaseOrderRecord) => {
    if (!recLocId || po.items.length === 0) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const firstItem = po.items[0];
      await receivePurchaseOrderGoods(
        hospitalId,
        po.po_id,
        {
          items: [
            {
              po_item_id: firstItem.po_item_id,
              location_id: recLocId,
              batch_number: recBatchNo || `LOT-${Date.now().toString().slice(-6)}`,
              expiry_date: recExpiry,
              delivered_quantity: recQty,
              accepted_quantity: recQty,
            },
          ],
        },
        `gr-${po.po_id}-${crypto.randomUUID()}`,
      );
      setRecBatchNo("");
      await refreshAll();
      setNotice("Goods receipt recorded into batch balance & ledger.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Goods receipt failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleRecall = async (batchId: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await issueBatchRecall(hospitalId, batchId, "Authorized inventory safety recall");
      await refreshAll();
      setNotice("Batch recalled and blocked from dispensing.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Recall failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleRunRecon = async () => {
    setErrorMsg(null);
    try {
      const res = await fetchLedgerReconciliation(hospitalId);
      setRecon(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Reconciliation check failed.");
    }
  };

  const handleVoiceQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    try {
      const res = await queryInventoryVoice(hospitalId, voiceText, voiceLang);
      setVoiceReply(res.response_text);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Voice query failed.");
    }
  };

  const filteredProducts = (dashboard?.products ?? []).filter((p) => {
    if (!searchQ.trim()) return true;
    const q = searchQ.trim().toLowerCase();
    return (
      p.product_name.toLowerCase().includes(q) ||
      p.sku.toLowerCase().includes(q) ||
      (p.barcode ?? "").toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Boxes className="h-6 w-6 text-[#0E5888]" />
            Pharmacy Inventory &amp; Batch Control
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            FEFO batch tracking, immutable stock ledger, supplier procurement, and live pharmacy reservations.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {dashboard && (
            <button
              type="button"
              disabled={busy || (!dashboard.inventory_enabled && cutover !== null && !cutover.ready_for_activation)}
              title={!dashboard.inventory_enabled && cutover && !cutover.ready_for_activation ? cutover.blockers.join(" ") : undefined}
              onClick={() => void handleToggleModule()}
              className={`rounded-xl border px-3 py-2 text-xs font-semibold disabled:opacity-50 ${
                dashboard.inventory_enabled
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                  : "border-amber-300 bg-amber-50 text-amber-900"
              }`}
            >
              {dashboard.inventory_enabled ? "Stock Deduction: ACTIVE" : "Enable Stock Deduction"}
            </button>
          )}
          <button
            type="button"
            onClick={() => void refreshAll()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </header>

      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">{errorMsg}</div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4" /> {notice}
        </div>
      )}

      <nav className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {(
          [
            ["overview", "Dashboard & Alerts"],
            ["products", "Products & Batches"],
            ["locations", "Storage Locations"],
            ["procurement", "Suppliers & Procurement"],
            ["operations", "Counts, Adjustments & Ledger"],
            ["reservations", "Reservations & Cutover"],
            ["reconciliation", "Reconciliation & Voice"],
          ] as Array<[TabKey, string]>
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            onClick={() => setTab(k)}
            className={`rounded-xl px-3.5 py-2 text-xs font-semibold border transition ${
              tab === k
                ? "bg-[#0E5888] text-white border-[#0E5888]"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "overview" && dashboard && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            {[
              ["Active Products", dashboard.stats.active_products, "text-slate-900"],
              ["Available SKUs", dashboard.stats.available_products, "text-emerald-700"],
              ["Low / Critical", dashboard.stats.low_stock_products + dashboard.stats.critical_stock_products, "text-amber-700"],
              ["Out of Stock", dashboard.stats.out_of_stock_products, "text-rose-700"],
              ["Expiring <=30d", dashboard.stats.expiring_30d_batches, "text-amber-800"],
              ["Open Reservations", dashboard.stats.open_reservations, "text-[#0E5888]"],
            ].map(([label, val, cls]) => (
              <div key={String(label)} className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
                <div className="text-[11px] font-semibold uppercase text-slate-500">{label}</div>
                <div className={`mt-1 text-2xl font-bold ${cls}`}>{val}</div>
              </div>
            ))}
          </div>

          <div className="grid lg:grid-cols-2 gap-6">
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Active Low-Stock &amp; Expiry Alerts ({dashboard.alerts.length})
              </h2>
              {dashboard.alerts.length === 0 ? (
                <p className="text-xs text-slate-500">No active inventory alerts.</p>
              ) : (
                <ul className="space-y-2 max-h-64 overflow-y-auto">
                  {dashboard.alerts.map((al) => (
                    <li key={al.alert_id} className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-950">
                      <span className="font-semibold uppercase text-[10px] mr-2">{al.alert_type.replaceAll("_", " ")}</span>
                      {al.message}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <ClipboardList className="h-4 w-4 text-[#0E5888]" />
                Recent Immutable Stock Movements
              </h2>
              {dashboard.recent_movements.length === 0 ? (
                <p className="text-xs text-slate-500">No stock movements recorded yet.</p>
              ) : (
                <div className="overflow-x-auto max-h-64 overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600 sticky top-0">
                      <tr>
                        <th className="px-2 py-1.5">Type</th>
                        <th className="px-2 py-1.5">Qty</th>
                        <th className="px-2 py-1.5">Ref</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {dashboard.recent_movements.map((m) => (
                        <tr key={m.movement_id}>
                          <td className="px-2 py-1.5 font-medium">{m.movement_type.replaceAll("_", " ")}</td>
                          <td className={`px-2 py-1.5 font-mono font-semibold ${m.signed_quantity.startsWith("-") ? "text-rose-700" : "text-emerald-700"}`}>
                            {m.signed_quantity} {m.base_unit}
                          </td>
                          <td className="px-2 py-1.5 text-slate-500">{m.reference_type}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>
        </div>
      )}

      {tab === "products" && (
        <div className="space-y-6">
          <div className="grid lg:grid-cols-2 gap-4">
            <form onSubmit={handleCreateProduct} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <PackagePlus className="h-4 w-4 text-[#0E5888]" /> Add Inventory Product
              </h2>
              <div className="grid sm:grid-cols-2 gap-2 text-xs">
                <input required placeholder="SKU *" value={sku} onChange={(e) => setSku(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                <input required placeholder="Product Name *" value={prodName} onChange={(e) => setProdName(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                <input placeholder="Barcode (optional)" value={prodBarcode} onChange={(e) => setProdBarcode(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2 font-mono" />
                <input placeholder="Reorder Threshold" value={prodThreshold} onChange={(e) => setProdThreshold(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                <input placeholder="Catalog UUID (optional link)" value={prodCatalogId} onChange={(e) => setProdCatalogId(e.target.value)} className="sm:col-span-2 rounded-lg border border-slate-200 px-2.5 py-2 font-mono" />
              </div>
              <button type="submit" disabled={busy} className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">
                Create Product
              </button>
            </form>

            <form onSubmit={handleBarcodeLookup} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <Search className="h-4 w-4 text-[#0E5888]" /> Barcode / GS1 Lookup
              </h2>
              <div className="flex gap-2">
                <input required placeholder="Scan or enter barcode / SKU" value={barcodeInput} onChange={(e) => setBarcodeInput(e.target.value)} className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-mono" />
                <button type="submit" className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">Lookup</button>
              </div>
              {barcodeResult && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{barcodeResult}</div>}
            </form>
          </div>

          <section className="rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="p-4 border-b border-slate-200 flex items-center justify-between gap-3">
              <h2 className="text-sm font-bold text-slate-900">Product Catalog &amp; Batch Stock</h2>
              <input placeholder="Filter SKU, name, barcode..." value={searchQ} onChange={(e) => setSearchQ(e.target.value)} className="w-64 rounded-lg border border-slate-200 px-3 py-1.5 text-xs" />
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-2.5">SKU / Product</th>
                    <th className="px-4 py-2.5">Physical</th>
                    <th className="px-4 py-2.5">Reserved</th>
                    <th className="px-4 py-2.5">Available</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredProducts.map((p) => (
                    <tr key={p.product_id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-slate-900">{p.product_name}</div>
                        <div className="text-[11px] font-mono text-slate-500">{p.sku} {p.barcode ? `· ${p.barcode}` : ""}</div>
                      </td>
                      <td className="px-4 py-3 font-mono">{p.physical_quantity} {p.base_unit}</td>
                      <td className="px-4 py-3 font-mono">{p.reserved_quantity} {p.base_unit}</td>
                      <td className="px-4 py-3 font-mono font-bold text-[#0E5888]">{p.available_quantity} {p.base_unit}</td>
                      <td className="px-4 py-3">
                        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold uppercase">{p.stock_status.replaceAll("_", " ")}</span>
                      </td>
                      <td className="px-4 py-3 text-right space-x-2">
                        {p.batches[0] && p.batches[0].batch_status === "available" && (
                          <button type="button" onClick={() => void handleRecall(p.batches[0].batch_id)} className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-50">
                            <ShieldAlert className="h-3 w-3" /> Recall Lot
                          </button>
                        )}
                        <Link href={`/staff/inventory/products/${p.product_id}`} className="inline-flex items-center rounded-lg bg-[#0E5888] px-3 py-1 text-[11px] font-semibold text-white">
                          Details
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}

      {tab === "locations" && (
        <div className="grid lg:grid-cols-2 gap-6">
          <form onSubmit={handleCreateLocation} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><MapPin className="h-4 w-4 text-[#0E5888]" /> Add Storage Location</h2>
            <input required placeholder="Location Code (e.g. MAIN-PHARM)" value={locCode} onChange={(e) => setLocCode(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs font-mono" />
            <input required placeholder="Location Name" value={locName} onChange={(e) => setLocName(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs" />
            <select value={locType} onChange={(e) => setLocType(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs">
              <option value="main_pharmacy">Main Pharmacy</option>
              <option value="central_store">Central Store</option>
              <option value="satellite_pharmacy">Satellite Pharmacy</option>
              <option value="quarantine">Quarantine</option>
            </select>
            <button type="submit" disabled={busy} className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">Add Location</button>
          </form>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Configured Locations ({locations.length})</h2>
            <ul className="divide-y divide-slate-100 text-xs">
              {locations.map((l) => (
                <li key={l.location_id} className="py-2 flex items-center justify-between">
                  <div>
                    <span className="font-mono font-semibold text-slate-900 mr-2">{l.code}</span>
                    <span>{l.name}</span>
                  </div>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase">{l.location_type.replaceAll("_", " ")}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}

      {tab === "procurement" && (
        <div className="space-y-6">
          <div className="grid lg:grid-cols-2 gap-4">
            <form onSubmit={handleCreateSupplier} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><Truck className="h-4 w-4 text-[#0E5888]" /> Add Verified Supplier</h2>
              <div className="grid sm:grid-cols-3 gap-2 text-xs">
                <input required placeholder="Code *" value={supCode} onChange={(e) => setSupCode(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2 font-mono" />
                <input required placeholder="Supplier Name *" value={supName} onChange={(e) => setSupName(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                <input type="number" placeholder="Lead Days" value={supLead} onChange={(e) => setSupLead(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              </div>
              <button type="submit" disabled={busy} className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">Create Supplier</button>
            </form>

            <form onSubmit={handleCreatePo} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900">Create Purchase Order</h2>
              <div className="grid sm:grid-cols-3 gap-2 text-xs">
                <select value={poSupId} onChange={(e) => setPoSupId(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                  {suppliers.map((s) => <option key={s.supplier_id} value={s.supplier_id}>{s.name}</option>)}
                </select>
                <select value={poProdId} onChange={(e) => setPoProdId(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                  {(dashboard?.products ?? []).map((p) => <option key={p.product_id} value={p.product_id}>{p.product_name}</option>)}
                </select>
                <input required placeholder="Qty" value={poQty} onChange={(e) => setPoQty(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              </div>
              <button type="submit" disabled={busy} className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">Submit PO</button>
            </form>
          </div>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-slate-900">Purchase Orders &amp; Goods Receiving</h2>
              <div className="flex flex-wrap gap-2 text-xs">
                <input placeholder="Batch #" value={recBatchNo} onChange={(e) => setRecBatchNo(e.target.value)} className="w-28 rounded-lg border border-slate-200 px-2 py-1 font-mono" />
                <input type="date" value={recExpiry} onChange={(e) => setRecExpiry(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1" />
                <input placeholder="Accept Qty" value={recQty} onChange={(e) => setRecQty(e.target.value)} className="w-20 rounded-lg border border-slate-200 px-2 py-1" />
                <select value={recLocId} onChange={(e) => setRecLocId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1">
                  {locations.map((l) => <option key={l.location_id} value={l.location_id}>{l.code}</option>)}
                </select>
              </div>
            </div>
            <div className="space-y-2">
              {pos.map((po) => (
                <div key={po.po_id} className="rounded-xl border border-slate-200 p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div>
                    <span className="font-mono font-bold text-slate-900 mr-2">{po.po_reference}</span>
                    <span className="text-slate-600">{po.supplier_name}</span>
                    <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase">{po.status.replaceAll("_", " ")}</span>
                  </div>
                  <div className="flex gap-2">
                    {po.status === "awaiting_approval" && (
                      <button type="button" onClick={() => void handleApprovePo(po.po_id)} className="rounded-lg bg-emerald-700 px-3 py-1.5 font-semibold text-white">Approve PO</button>
                    )}
                    {(po.status === "approved" || po.status === "partially_received") && (
                      <button type="button" onClick={() => void handleReceivePo(po)} className="rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white">Receive Batch</button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {(tab === "operations" || tab === "reservations") && (
        <InventoryOperationsPanel
          hospitalId={hospitalId}
          mode={tab}
          dashboard={dashboard}
          locations={locations}
          counts={counts}
          adjustments={adjustments}
          transfers={transfers}
          recalls={recalls}
          reservations={reservations}
          movements={movements}
          cutover={cutover}
          onRefresh={refreshAll}
          onError={setErrorMsg}
          onNotice={setNotice}
        />
      )}

      {tab === "reconciliation" && (
        <div className="grid lg:grid-cols-2 gap-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Ledger vs Balance Reconciliation</h2>
            <button type="button" onClick={() => void handleRunRecon()} className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">
              Verify Ledger Consistency
            </button>
            {recon && (
              <div className={`rounded-xl border p-3 text-xs ${recon.consistent ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-rose-200 bg-rose-50 text-rose-900"}`}>
                Balances checked: <strong>{recon.balances_checked}</strong> · Status:{" "}
                <strong>{recon.consistent ? "CONSISTENT (0 discrepancies)" : `${recon.discrepancies.length} discrepancy(s)`}</strong>
              </div>
            )}
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <MessageSquare className="h-4 w-4 text-[#0E5888]" /> Authorized Read-Only Inventory Voice Query
            </h2>
            <form onSubmit={handleVoiceQuery} className="space-y-2">
              <div className="flex gap-2">
                <select value={voiceLang} onChange={(e) => setVoiceLang(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 text-xs">
                  <option value="en-IN">English</option>
                  <option value="hi-IN">Hindi</option>
                  <option value="gu-IN">Gujarati</option>
                </select>
                <input required placeholder="Ask: Which batches expire this month? / Which medicines are low in stock?" value={voiceText} onChange={(e) => setVoiceText(e.target.value)} className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs" />
                <button
                  type="button"
                  onClick={() => {
                    const SpeechRec = (
                      window as unknown as {
                        SpeechRecognition?: new () => { lang: string; onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onend: (() => void) | null; start: () => void };
                        webkitSpeechRecognition?: new () => { lang: string; onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onend: (() => void) | null; start: () => void };
                      }
                    ).SpeechRecognition ?? (
                      window as unknown as {
                        webkitSpeechRecognition?: new () => { lang: string; onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onend: (() => void) | null; start: () => void };
                      }
                    ).webkitSpeechRecognition;
                    if (!SpeechRec) {
                      setErrorMsg("Browser speech recognition is unavailable; type your inventory query.");
                      return;
                    }
                    const rec = new SpeechRec();
                    rec.lang = voiceLang;
                    setListening(true);
                    rec.onresult = (ev) => {
                      const transcript = ev.results?.[0]?.[0]?.transcript ?? "";
                      if (transcript) setVoiceText(transcript);
                    };
                    rec.onend = () => setListening(false);
                    rec.start();
                  }}
                  className={`rounded-xl border px-3 py-2 text-xs font-semibold ${listening ? "border-rose-300 bg-rose-50 text-rose-800" : "border-slate-200 bg-white text-slate-700"}`}
                  title="Speak inventory query"
                >
                  <Mic className="h-4 w-4" />
                </button>
                <button type="submit" className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white">Ask</button>
              </div>
              {voiceReply && <div className="rounded-xl border border-sky-200 bg-sky-50 p-3 text-xs text-slate-800">{voiceReply}</div>}
            </form>
          </section>
        </div>
      )}
      <SayviaCopilotPanel
        roleContext="inventory"
        hospitalId={hospitalId}
        compact
        title="SAYVIA Inventory Copilot"
        subtitle="Query low-stock medicines, expiring batches, and storage locations"
      />
    </div>
  );
}

export default function InventoryWorkspacePage() {
  return (
    <StaffWorkspace>
      <InventoryWorkspaceInner />
    </StaffWorkspace>
  );
}
