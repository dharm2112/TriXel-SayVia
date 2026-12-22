import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  closeCashierShift,
  collectPayment,
  createInvoice,
  fetchBillingDashboard,
  fetchPatientTrackingBilling,
  openCashierShift,
  requestInvoiceDiscount,
  requestRefund,
  reviewDiscount,
  reviewRefund,
  runBillingReconciliation,
} from "./billing-api";

describe("billing-api", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("calls billing dashboard, invoice, payment with Idempotency-Key, discount, shift, refund, reconciliation, and patient tracking endpoints", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify({ ok: true, invoices: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await fetchBillingDashboard("hosp-1");
    await createInvoice("hosp-1", { patient_id: "pat-1", charge_ids: ["ch-1"] }, "idem-inv-1");
    await requestInvoiceDiscount("hosp-1", "inv-1", { discount_type: "percentage", requested_value: "10", reason: "Senior" });
    await reviewDiscount("hosp-1", "disc-1", true);
    await openCashierShift("hosp-1", "1000.00");
    await collectPayment("hosp-1", { invoice_id: "inv-1", payment_method: "cash", amount: "200.00" }, "idem-pay-1");
    await closeCashierShift("hosp-1", "shift-1", "1200.00");
    await requestRefund("hosp-1", { payment_id: "pay-1", amount: "50.00", reason: "Return" }, "idem-ref-1");
    await reviewRefund("hosp-1", "ref-1", true);
    await runBillingReconciliation("hosp-1");
    await fetchPatientTrackingBilling("track-sess-1");

    expect(fetchMock).toHaveBeenCalledTimes(11);
    const payCall = fetchMock.mock.calls[5];
    expect(payCall[0]).toContain("/api/v1/billing/payments");
    const payHeaders = new Headers((payCall[1] as RequestInit).headers);
    expect(payHeaders.get("Idempotency-Key")).toBe("idem-pay-1");
    expect(payHeaders.get("X-Hospital-ID")).toBe("hosp-1");
    const trackCall = fetchMock.mock.calls[10];
    expect(trackCall[0]).toContain("/api/v1/billing/patient/summary");
    const trackHeaders = new Headers((trackCall[1] as RequestInit).headers);
    expect(trackHeaders.get("X-Tracking-Session")).toBe("track-sess-1");
  });
});
