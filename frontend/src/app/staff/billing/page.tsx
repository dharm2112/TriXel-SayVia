"use client";

import { useCallback, useContext, useEffect, useState } from "react";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import {
  CheckCircle2,
  CreditCard,
  FileText,
  MessageSquare,
  Receipt,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import {
  closeCashierShift,
  collectPayment,
  confirmPaymentWebhook,
  confirmRefund,
  createBillingService,
  createInvoice,
  failRefund,
  fetchBillingDashboard,
  fetchBillingServices,
  fetchGatewayStatus,
  fetchPatientBillingSummary,
  fetchReconciliationExceptions,
  fetchRefunds,
  fetchShifts,
  openCashierShift,
  queryStaffBillingVoice,
  recordCashDrawerMovement,
  requestInvoiceDiscount,
  requestRefund,
  resolveReconciliationException,
  reviewClosedShift,
  reviewDiscount,
  reviewRefund,
  runBillingReconciliation,
  setMedicationPrice,
  setServicePrice,
  type BillingDashboardData,
  type PatientBillingSummary,
} from "@/lib/billing-api";
import { connectQueueWebSocket, fetchStaffWsTicket } from "@/lib/queue-api";

type TabKey = "dashboard" | "patients" | "pricing" | "shifts" | "reconciliation";

function BillingWorkspaceInner() {
  const workspace = useContext(StaffWorkspaceContext);
  const hospitalId = workspace?.hospitalId ?? "";

  const [tab, setTab] = useState<TabKey>("dashboard");
  const [dashboard, setDashboard] = useState<BillingDashboardData | null>(null);
  const [services, setServices] = useState<Array<Record<string, unknown>>>([]);
  const [shifts, setShifts] = useState<Array<Record<string, unknown>>>([]);
  const [refunds, setRefunds] = useState<Array<Record<string, unknown>>>([]);
  const [gatewayStatus, setGatewayStatus] = useState<{ payment_provider: string; payment_mode: string; online_enabled: boolean; cash_enabled: boolean } | null>(null);
  const [reconExceptions, setReconExceptions] = useState<Array<Record<string, unknown>>>([]);
  const [drawerAmt, setDrawerAmt] = useState("100.00");
  const [drawerType, setDrawerType] = useState<"cash_addition" | "cash_removal">("cash_addition");
  const [drawerNote, setDrawerNote] = useState("Petty cash float");

  const [patientIdInput, setPatientIdInput] = useState("");
  const [patientSummary, setPatientSummary] = useState<PatientBillingSummary | null>(null);
  const [selectedChargeIds, setSelectedChargeIds] = useState<string[]>([]);

  const [payInvId, setPayInvId] = useState("");
  const [payMethod, setPayMethod] = useState("cash");
  const [payAmount, setPayAmount] = useState("");
  const [simulatePending, setSimulatePending] = useState(false);

  const [discInvId, setDiscInvId] = useState("");
  const [discVal, setDiscVal] = useState("");
  const [discReason, setDiscReason] = useState("");
  const [pendingDiscId, setPendingDiscId] = useState("");

  const [svcCode, setSvcCode] = useState("");
  const [svcName, setSvcName] = useState("");
  const [svcCat, setSvcCat] = useState("consultation_new");
  const [priceSvcId, setPriceSvcId] = useState("");
  const [priceAmt, setPriceAmt] = useState("500");

  const [medProdId, setMedProdId] = useState("");
  const [medPrice, setMedPrice] = useState("5");

  const [openCash, setOpenCash] = useState("1000");
  const [closeCash, setCloseCash] = useState("");
  const [closeExp, setCloseExp] = useState("");

  const [refPayId, setRefPayId] = useState("");
  const [refAmt, setRefAmt] = useState("");
  const [refReason, setRefReason] = useState("");

  const [recon, setRecon] = useState<Record<string, unknown> | null>(null);
  const [voiceText, setVoiceText] = useState("");
  const [voiceLang, setVoiceLang] = useState("en-IN");
  const [voiceReply, setVoiceReply] = useState<string | null>(null);

  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    if (!hospitalId) return;
    setErrorMsg(null);
    try {
      const [d, svcs, shfs, rfs] = await Promise.all([
        fetchBillingDashboard(hospitalId),
        fetchBillingServices(hospitalId).catch(() => []),
        fetchShifts(hospitalId).catch(() => []),
        fetchRefunds(hospitalId).catch(() => []),
      ]);
      setDashboard(d);
      setServices(svcs);
      setShifts(shfs);
      setRefunds(rfs);
      if (!priceSvcId && svcs.length > 0) setPriceSvcId(String(svcs[0].service_id));
      if (patientIdInput.trim()) {
        const ps = await fetchPatientBillingSummary(hospitalId, patientIdInput.trim()).catch(() => null);
        if (ps) setPatientSummary(ps);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load billing workspace.");
    }
  }, [hospitalId, patientIdInput, priceSvcId]);

  useEffect(() => {
    if (!hospitalId) return;
    let cancelled = false;
    void Promise.all([
      fetchBillingDashboard(hospitalId),
      fetchBillingServices(hospitalId).catch(() => []),
      fetchShifts(hospitalId).catch(() => []),
      fetchRefunds(hospitalId).catch(() => []),
      fetchGatewayStatus(hospitalId).catch(() => null),
      fetchReconciliationExceptions(hospitalId).catch(() => []),
    ])
      .then(([d, svcs, shfs, rfs, gw, excs]) => {
        if (cancelled) return;
        setDashboard(d);
        setServices(svcs);
        setShifts(shfs);
        setRefunds(rfs);
        if (gw) setGatewayStatus(gw);
        setReconExceptions(excs);
        if (svcs.length > 0) setPriceSvcId((prev) => prev || String(svcs[0].service_id));
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : "Could not load billing workspace.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId]);

  useEffect(() => {
    if (!hospitalId) return;
    const stopWs = connectQueueWebSocket(() => {}, {
      hospitalId,
      getWsTicket: () => fetchStaffWsTicket(hospitalId),
      onAnyEvent: (ev) => {
        const evt = typeof ev.event === "string" ? ev.event : "";
        if (evt.startsWith("billing.")) {
          void refreshAll();
        }
      },
      onReconnect: () => {
        void refreshAll();
      },
    });
    return () => {
      stopWs();
    };
  }, [hospitalId, refreshAll]);

  if (!workspace?.hospitalId) return null;

  const runAction = async (fn: () => Promise<void>, okMsg: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      await fn();
      await refreshAll();
      setNotice(okMsg);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Billing operation failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Receipt className="h-6 w-6 text-[#0E5888]" />
            Hospital Billing, Invoicing &amp; Payments
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            Dynamic service pricing, consultation &amp; batch-level pharmacy billing, split payments, shifts, and double-entry ledger.
          </p>
          {gatewayStatus && (
            <p className="text-[11px] font-medium text-slate-600 mt-1">
              Gateway: <span className="font-mono uppercase">{gatewayStatus.payment_provider}</span> ({gatewayStatus.payment_mode}) · Online:{" "}
              <strong className={gatewayStatus.online_enabled ? "text-emerald-700" : "text-amber-700"}>
                {gatewayStatus.online_enabled ? "Configured" : "Disabled (Cash Available)"}
              </strong>
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={() => void refreshAll()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </header>

      {errorMsg && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">{errorMsg}</div>}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4" /> {notice}
        </div>
      )}

      <nav className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {(
          [
            ["dashboard", "Billing Dashboard"],
            ["patients", "Patient Billing & Payments"],
            ["pricing", "Catalog & Pricing"],
            ["shifts", "Cashier Shifts & Refunds"],
            ["reconciliation", "Reconciliation & Voice"],
          ] as Array<[TabKey, string]>
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            onClick={() => setTab(k)}
            className={`rounded-xl px-3.5 py-2 text-xs font-semibold border transition ${
              tab === k ? "bg-[#0E5888] text-white border-[#0E5888]" : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "dashboard" && dashboard && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="text-slate-500">Today Invoiced</div>
              <div className="mt-1 text-lg font-bold text-slate-900">INR {dashboard.today_invoiced}</div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="text-slate-500">Today Collections</div>
              <div className="mt-1 text-lg font-bold text-emerald-700">INR {dashboard.today_collections}</div>
              <div className="text-[11px] text-slate-500">Cash: {dashboard.cash_collections} · Digital: {dashboard.digital_collections}</div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="text-slate-500">Total Outstanding</div>
              <div className="mt-1 text-lg font-bold text-amber-700">INR {dashboard.outstanding_amount}</div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="text-slate-500">Pending Items</div>
              <div className="mt-1 text-xs font-semibold text-slate-800">
                Payments: {dashboard.pending_payments} · Refunds: {dashboard.pending_refunds} · Price Exc: {dashboard.pending_price_exceptions}
              </div>
            </div>
          </div>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Recent Invoices</h2>
            {dashboard.recent_invoices.length === 0 ? (
              <p className="text-xs text-slate-500">No invoices issued yet.</p>
            ) : (
              <div className="space-y-2">
                {dashboard.recent_invoices.map((inv) => (
                  <div key={inv.invoice_id} className="rounded-xl border border-slate-200 p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <span className="font-mono font-bold text-slate-900 mr-2">{inv.invoice_number}</span>
                      <span className="text-slate-700">{inv.patient_name ?? inv.patient_id.slice(0, 8)}</span>
                      <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase">{inv.status}</span>
                    </div>
                    <div className="flex items-center gap-3">
                      <span>Net: <strong>{inv.currency} {inv.net_amount}</strong></span>
                      <span>Out: <strong className="text-amber-700">{inv.currency} {inv.outstanding_amount}</strong></span>
                      <button
                        type="button"
                        onClick={() => {
                          setPatientIdInput(inv.patient_id);
                          setPayInvId(inv.invoice_id);
                          setPayAmount(inv.outstanding_amount);
                          setTab("patients");
                        }}
                        className="rounded-lg bg-[#0E5888] px-2.5 py-1 font-semibold text-white"
                      >
                        Open
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {tab === "patients" && (
        <div className="space-y-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Load Patient Financial Workspace</h2>
            <div className="flex flex-wrap gap-2 text-xs">
              <input
                type="text"
                placeholder="Patient UUID *"
                value={patientIdInput}
                onChange={(e) => setPatientIdInput(e.target.value)}
                className="flex-1 min-w-[260px] rounded-lg border border-slate-200 px-3 py-2 font-mono"
              />
              <button
                type="button"
                disabled={busy || !patientIdInput.trim()}
                onClick={() =>
                  void runAction(async () => {
                    const ps = await fetchPatientBillingSummary(hospitalId, patientIdInput.trim());
                    setPatientSummary(ps);
                    setSelectedChargeIds(ps.charges.filter((c) => c.status === "unbilled").map((c) => c.charge_id));
                  }, "Patient billing account loaded.")
                }
                className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
              >
                Load Patient Billing
              </button>
            </div>
          </section>

          {patientSummary && (
            <div className="space-y-6">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
                <div className="rounded-xl border border-slate-200 bg-white p-3">Billed: <strong>INR {patientSummary.account.total_billed}</strong></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">Paid: <strong className="text-emerald-700">INR {patientSummary.account.total_paid}</strong></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">Credited: <strong>INR {patientSummary.account.total_credited}</strong></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">Advance: <strong>INR {patientSummary.account.available_advance}</strong></div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">Outstanding: <strong className="text-amber-700">INR {patientSummary.account.outstanding_balance}</strong></div>
              </div>

              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-bold text-slate-900">Unbilled &amp; Recognized Charges</h3>
                  <button
                    type="button"
                    disabled={busy || selectedChargeIds.length === 0}
                    onClick={() =>
                      void runAction(async () => {
                        const inv = await createInvoice(
                          hospitalId,
                          { patient_id: patientSummary.patient_id, charge_ids: selectedChargeIds },
                          `inv-${patientSummary.patient_id}-${crypto.randomUUID()}`,
                        );
                        setPayInvId(inv.invoice_id);
                        setPayAmount(inv.outstanding_amount);
                        setDiscInvId(inv.invoice_id);
                        setSelectedChargeIds([]);
                      }, "Invoice issued.")
                    }
                    className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white disabled:opacity-40"
                  >
                    Issue Invoice ({selectedChargeIds.length})
                  </button>
                </div>
                <div className="space-y-1.5 text-xs">
                  {patientSummary.charges.map((c) => (
                    <label key={c.charge_id} className="flex items-center justify-between rounded-lg border border-slate-100 p-2">
                      <span className="flex items-center gap-2">
                        {c.status === "unbilled" && (
                          <input
                            type="checkbox"
                            checked={selectedChargeIds.includes(c.charge_id)}
                            onChange={(e) =>
                              setSelectedChargeIds((prev) =>
                                e.target.checked ? [...prev, c.charge_id] : prev.filter((id) => id !== c.charge_id),
                              )
                            }
                          />
                        )}
                        <strong>{c.description}</strong> ({c.quantity} {c.unit} @ {c.unit_price})
                      </span>
                      <span>
                        INR <strong>{c.net_amount}</strong> · <span className="uppercase text-[10px]">{c.status}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </section>

              <div className="grid lg:grid-cols-2 gap-6">
                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                  <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2"><CreditCard className="h-4 w-4 text-[#0E5888]" /> Collect Payment</h3>
                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <select value={payInvId} onChange={(e) => setPayInvId(e.target.value)} className="col-span-2 rounded-lg border border-slate-200 px-2 py-2">
                      <option value="">Select Invoice *</option>
                      {patientSummary.invoices.map((i) => (
                        <option key={i.invoice_id} value={i.invoice_id}>
                          {i.invoice_number} (Out: {i.outstanding_amount})
                        </option>
                      ))}
                    </select>
                    <select value={payMethod} onChange={(e) => setPayMethod(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2">
                      <option value="cash">Cash</option>
                      <option value="upi">UPI (Simulated)</option>
                      <option value="card">Card (Simulated)</option>
                      <option value="bank_transfer">Bank Transfer</option>
                    </select>
                    <input type="text" placeholder="Amount *" value={payAmount} onChange={(e) => setPayAmount(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 font-mono" />
                    <label className="col-span-2 inline-flex items-center gap-2">
                      <input type="checkbox" checked={simulatePending} onChange={(e) => setSimulatePending(e.target.checked)} />
                      Simulate Gateway Pending (requires webhook confirmation)
                    </label>
                  </div>
                  <button
                    type="button"
                    disabled={busy || !payInvId || !payAmount}
                    onClick={() =>
                      void runAction(async () => {
                        await collectPayment(
                          hospitalId,
                          {
                            invoice_id: payInvId,
                            payment_method: payMethod,
                            amount: payAmount,
                            shift_id: dashboard?.open_shift?.shift_id ?? null,
                            simulate_pending: simulatePending,
                          },
                          `pay-${payInvId}-${crypto.randomUUID()}`,
                        );
                      }, simulatePending ? "Pending payment created." : "Payment confirmed & receipt generated.")
                    }
                    className="rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white"
                  >
                    Record Payment
                  </button>

                  {patientSummary.payments.filter((p) => p.status === "pending").map((p) => (
                    <div key={p.payment_id} className="flex items-center justify-between rounded-lg bg-amber-50 p-2 text-xs">
                      <span>Pending {p.payment_reference}: INR {p.amount}</span>
                      <button
                        type="button"
                        onClick={() =>
                          void runAction(async () => {
                            await confirmPaymentWebhook(hospitalId, {
                              provider_event_id: `evt-${crypto.randomUUID()}`,
                              payment_id: p.payment_id,
                              provider_status: "captured",
                              amount: p.amount,
                            });
                          }, "Webhook payment confirmed.")
                        }
                        className="rounded bg-amber-700 px-2.5 py-1 font-semibold text-white"
                      >
                        Confirm Webhook
                      </button>
                    </div>
                  ))}
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                  <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2"><FileText className="h-4 w-4 text-[#0E5888]" /> Discount Request &amp; Approval</h3>
                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <select value={discInvId} onChange={(e) => setDiscInvId(e.target.value)} className="col-span-2 rounded-lg border border-slate-200 px-2 py-2">
                      <option value="">Select Invoice *</option>
                      {patientSummary.invoices.map((i) => (
                        <option key={i.invoice_id} value={i.invoice_id}>{i.invoice_number}</option>
                      ))}
                    </select>
                    <input type="text" placeholder="Fixed Amount" value={discVal} onChange={(e) => setDiscVal(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2" />
                    <input type="text" placeholder="Reason (min 5 chars)" value={discReason} onChange={(e) => setDiscReason(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2" />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={busy || !discInvId || !discVal}
                      onClick={() =>
                        void runAction(async () => {
                          const d = await requestInvoiceDiscount(hospitalId, discInvId, {
                            discount_type: "fixed",
                            requested_value: discVal,
                            reason: discReason,
                          });
                          setPendingDiscId(d.discount_id);
                        }, "Discount requested.")
                      }
                      className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white"
                    >
                      Request Discount
                    </button>
                    {pendingDiscId && (
                      <button
                        type="button"
                        onClick={() =>
                          void runAction(async () => {
                            await reviewDiscount(hospitalId, pendingDiscId, true);
                            setPendingDiscId("");
                          }, "Discount approved.")
                        }
                        className="rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white"
                      >
                        Approve Discount
                      </button>
                    )}
                  </div>
                </section>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "pricing" && (
        <div className="grid lg:grid-cols-2 gap-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Service Catalog &amp; Consultation Fees</h2>
            <div className="grid grid-cols-3 gap-2 text-xs">
              <input placeholder="Code *" value={svcCode} onChange={(e) => setSvcCode(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 font-mono" />
              <input placeholder="Display Name *" value={svcName} onChange={(e) => setSvcName(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2" />
              <select value={svcCat} onChange={(e) => setSvcCat(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2">
                <option value="registration">Registration</option>
                <option value="consultation_new">New Consultation</option>
                <option value="consultation_followup">Follow-up Consultation</option>
                <option value="procedure">Procedure</option>
              </select>
            </div>
            <button
              type="button"
              disabled={busy || !svcCode || !svcName}
              onClick={() =>
                void runAction(async () => {
                  await createBillingService(hospitalId, { service_code: svcCode, display_name: svcName, category: svcCat });
                  setSvcCode("");
                  setSvcName("");
                }, "Service created.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white"
            >
              Add Service
            </button>

            <div className="grid grid-cols-2 gap-2 text-xs pt-3 border-t border-slate-100">
              <select value={priceSvcId} onChange={(e) => setPriceSvcId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2">
                {services.map((s) => (
                  <option key={String(s.service_id)} value={String(s.service_id)}>{String(s.display_name)}</option>
                ))}
              </select>
              <input placeholder="Price (INR)" value={priceAmt} onChange={(e) => setPriceAmt(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 font-mono" />
            </div>
            <button
              type="button"
              disabled={busy || !priceSvcId}
              onClick={() =>
                void runAction(async () => {
                  await setServicePrice(hospitalId, { service_id: priceSvcId, unit_price: priceAmt });
                }, "Service price updated.")
              }
              className="rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white"
            >
              Set Service Price
            </button>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Medication Selling Price</h2>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <input placeholder="Product UUID *" value={medProdId} onChange={(e) => setMedProdId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 font-mono" />
              <input placeholder="Selling Price (INR)" value={medPrice} onChange={(e) => setMedPrice(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 font-mono" />
            </div>
            <button
              type="button"
              disabled={busy || !medProdId}
              onClick={() =>
                void runAction(async () => {
                  await setMedicationPrice(hospitalId, { product_id: medProdId.trim(), selling_price: medPrice });
                }, "Medication selling price updated.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white"
            >
              Save Medication Price
            </button>
          </section>
        </div>
      )}

      {tab === "shifts" && (
        <div className="grid lg:grid-cols-2 gap-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><Wallet className="h-4 w-4 text-[#0E5888]" /> Cashier Shifts</h2>
            <div className="flex gap-2 text-xs">
              <input placeholder="Opening Cash" value={openCash} onChange={(e) => setOpenCash(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 font-mono" />
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void runAction(async () => {
                    await openCashierShift(hospitalId, openCash);
                  }, "Cashier shift opened.")
                }
                className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
              >
                Open Shift
              </button>
            </div>
            <div className="space-y-2 text-xs">
              {shifts.map((s) => (
                <div key={String(s.shift_id)} className="rounded-xl border border-slate-200 p-3 space-y-2">
                  <div className="flex justify-between">
                    <strong className="font-mono">{String(s.shift_reference)}</strong>
                    <span className="uppercase">{String(s.status)}</span>
                  </div>
                  <div>Open: {String(s.opening_cash)} · Cash Col: {String(s.cash_collected)} · Digital: {String(s.digital_collected)} · Expected: {String(s.expected_closing_cash)}</div>
                  {String(s.status) === "open" && (
                    <div className="space-y-2">
                      <div className="flex flex-wrap gap-2">
                        <select value={drawerType} onChange={(e) => setDrawerType(e.target.value as "cash_addition" | "cash_removal")} className="rounded border border-slate-200 px-2 py-1">
                          <option value="cash_addition">Cash Addition</option>
                          <option value="cash_removal">Cash Removal</option>
                        </select>
                        <input placeholder="Amount" value={drawerAmt} onChange={(e) => setDrawerAmt(e.target.value)} className="w-24 rounded border border-slate-200 px-2 py-1" />
                        <input placeholder="Notes" value={drawerNote} onChange={(e) => setDrawerNote(e.target.value)} className="flex-1 rounded border border-slate-200 px-2 py-1" />
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(async () => {
                              await recordCashDrawerMovement(hospitalId, String(s.shift_id), { movement_type: drawerType, amount: drawerAmt, notes: drawerNote });
                            }, "Cash drawer movement recorded.")
                          }
                          className="rounded-lg bg-slate-700 px-3 py-1 font-semibold text-white"
                        >
                          Record Drawer
                        </button>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <input placeholder="Counted Cash" value={closeCash} onChange={(e) => setCloseCash(e.target.value)} className="w-28 rounded border border-slate-200 px-2 py-1" />
                        <input placeholder="Variance explanation" value={closeExp} onChange={(e) => setCloseExp(e.target.value)} className="flex-1 rounded border border-slate-200 px-2 py-1" />
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(async () => {
                              await closeCashierShift(hospitalId, String(s.shift_id), closeCash, closeExp || undefined);
                            }, "Shift closed.")
                          }
                          className="rounded-lg bg-amber-700 px-3 py-1 font-semibold text-white"
                        >
                          Close Shift
                        </button>
                      </div>
                    </div>
                  )}
                  {String(s.status) === "closed" && (
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(async () => {
                          await reviewClosedShift(hospitalId, String(s.shift_id));
                        }, "Shift reviewed.")
                      }
                      className="rounded-lg bg-emerald-700 px-3 py-1 font-semibold text-white"
                    >
                      Review &amp; Approve Shift
                    </button>
                  )}
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Refund Requests &amp; Approvals</h2>
            <div className="grid grid-cols-3 gap-2 text-xs">
              <input placeholder="Payment UUID *" value={refPayId} onChange={(e) => setRefPayId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2 font-mono" />
              <input placeholder="Amount" value={refAmt} onChange={(e) => setRefAmt(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2" />
              <input placeholder="Reason" value={refReason} onChange={(e) => setRefReason(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2" />
            </div>
            <button
              type="button"
              disabled={busy || !refPayId || !refAmt}
              onClick={() =>
                void runAction(async () => {
                  await requestRefund(
                    hospitalId,
                    { payment_id: refPayId.trim(), amount: refAmt, reason: refReason, shift_id: dashboard?.open_shift?.shift_id ?? null },
                    `ref-${refPayId}-${crypto.randomUUID()}`,
                  );
                }, "Refund requested.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white"
            >
              Request Refund
            </button>
            <div className="space-y-2 text-xs">
              {refunds.map((r) => (
                <div key={String(r.refund_id)} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-2.5">
                  <div>
                    <strong className="font-mono mr-2">{String(r.refund_reference)}</strong>
                    INR {String(r.amount)} · {String(r.status)}
                  </div>
                  <div className="flex gap-1.5">
                    {String(r.status) === "requested" && (
                      <>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(async () => {
                              await reviewRefund(hospitalId, String(r.refund_id), true);
                            }, "Refund approved.")
                          }
                          className="rounded-lg bg-emerald-700 px-2.5 py-1 font-semibold text-white"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(async () => {
                              await reviewRefund(hospitalId, String(r.refund_id), false);
                            }, "Refund rejected.")
                          }
                          className="rounded-lg bg-rose-700 px-2.5 py-1 font-semibold text-white"
                        >
                          Reject
                        </button>
                      </>
                    )}
                    {(String(r.status) === "approved" || String(r.status) === "pending_provider") && (
                      <>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(async () => {
                              await confirmRefund(hospitalId, String(r.refund_id), dashboard?.open_shift?.shift_id ?? null);
                            }, "Refund confirmed & credit note issued.")
                          }
                          className="rounded-lg bg-[#0E5888] px-2.5 py-1 font-semibold text-white"
                        >
                          Confirm Refund
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(async () => {
                              await failRefund(hospitalId, String(r.refund_id), "Provider payout failed");
                            }, "Refund marked failed.")
                          }
                          className="rounded-lg border border-rose-300 px-2.5 py-1 font-semibold text-rose-700"
                        >
                          Mark Failed
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {tab === "reconciliation" && (
        <div className="grid lg:grid-cols-2 gap-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-[#0E5888]" /> Double-Entry Financial Reconciliation</h2>
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void runAction(async () => {
                  setRecon(await runBillingReconciliation(hospitalId));
                  setReconExceptions(await fetchReconciliationExceptions(hospitalId).catch(() => []));
                }, "Financial reconciliation completed.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white"
            >
              Run Financial Reconciliation
            </button>
            {recon && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs space-y-1">
                <div>Status: <strong className="uppercase">{String(recon.status)}</strong></div>
                <div>Invoiced: INR {String(recon.total_invoiced)} · Collected: INR {String(recon.total_collected)} · Refunded: INR {String(recon.total_refunded)} · Outstanding: INR {String(recon.total_outstanding)}</div>
              </div>
            )}
            {reconExceptions.length > 0 && (
              <div className="space-y-2 text-xs pt-2">
                <div className="font-semibold text-slate-700">Reconciliation Exceptions ({reconExceptions.length})</div>
                {reconExceptions.slice(0, 10).map((ex) => (
                  <div key={String(ex.exception_id)} className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 p-2">
                    <div>
                      <strong className="font-mono">{String(ex.exception_type)}</strong> · {String(ex.status)}
                      <div className="text-slate-600">{String(ex.description)}</div>
                    </div>
                    {String(ex.status) === "open" && (
                      <button
                        type="button"
                        onClick={() =>
                          void runAction(async () => {
                            await resolveReconciliationException(hospitalId, String(ex.exception_id), { status: "resolved", resolution_note: "Reviewed and resolved by staff" });
                          }, "Exception resolved.")
                        }
                        className="rounded bg-[#0E5888] px-2.5 py-1 font-semibold text-white"
                      >
                        Resolve
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><MessageSquare className="h-4 w-4 text-[#0E5888]" /> Authorized Read-Only Billing Voice Query</h2>
            <div className="flex gap-2 text-xs">
              <select value={voiceLang} onChange={(e) => setVoiceLang(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-2">
                <option value="en-IN">English</option>
                <option value="hi-IN">Hindi</option>
                <option value="gu-IN">Gujarati</option>
              </select>
              <input placeholder="Show today's total collections / unpaid invoices" value={voiceText} onChange={(e) => setVoiceText(e.target.value)} className="flex-1 rounded-lg border border-slate-200 px-3 py-2" />
              <button
                type="button"
                onClick={() =>
                  void runAction(async () => {
                    const r = await queryStaffBillingVoice(hospitalId, voiceText, voiceLang);
                    setVoiceReply(r.response_text);
                  }, "Voice query answered.")
                }
                className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
              >
                Ask
              </button>
            </div>
            {voiceReply && <div className="rounded-xl border border-sky-200 bg-sky-50 p-3 text-xs text-slate-800">{voiceReply}</div>}
          </section>
        </div>
      )}
      <SayviaCopilotPanel
        roleContext="billing"
        hospitalId={hospitalId}
        compact
        title="SAYVIA Billing Copilot"
        subtitle="Query collections, outstanding invoices, and pending refunds"
      />
    </div>
  );
}

export default function BillingWorkspacePage() {
  return (
    <StaffWorkspace>
      <BillingWorkspaceInner />
    </StaffWorkspace>
  );
}
