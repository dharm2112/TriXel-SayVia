import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  evaluatePharmacyVerification,
  PharmacyComparisonCard,
} from "./pharmacy-comparison-card";

const baseExpected = {
  medicineName: "Amoxicillin",
  strength: "500mg",
  form: "capsule",
  quantity: "10 tablets",
  unit: "tablets",
  expectedBarcode: "8901234567890",
  expectedBatchNumbers: ["BATCH-A1"],
};

describe("evaluatePharmacyVerification & PharmacyComparisonCard", () => {
  it("returns awaiting_selection when nothing is selected or scanned", () => {
    const res = evaluatePharmacyVerification({
      expected: baseExpected,
      selected: null,
      referenceDate: "2026-06-01",
    });
    expect(res.status).toBe("awaiting_selection");
  });

  it("returns awaiting_verification when SKU exists without scan or batch", () => {
    const res = evaluatePharmacyVerification({
      expected: baseExpected,
      selected: { sku: "AMOX-500", quantity: "10", unit: "tablets" },
      referenceDate: "2026-06-01",
    });
    expect(res.status).toBe("awaiting_verification");
  });

  it("returns insufficient_information when independent strength or expiry is missing", () => {
    const res = evaluatePharmacyVerification({
      expected: baseExpected,
      selected: {
        sku: "AMOX-500",
        scannedBarcode: "8901234567890",
        batchNumber: "BATCH-A1",
        quantity: "10",
        unit: "tablets",
      },
      referenceDate: "2026-06-01",
    });
    expect(res.status).toBe("insufficient_information");
  });

  it("detects incorrect product, wrong strength, incorrect batch, and quantity mismatch", () => {
    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: {
          medicineName: "Azithromycin",
          strength: "500mg",
          batchNumber: "BATCH-A1",
          expiryDate: "2027-01-01",
          quantity: "10",
          unit: "tablets",
        },
        referenceDate: "2026-06-01",
      }).status
    ).toBe("mismatch");

    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: {
          medicineName: "Amoxicillin",
          strength: "250mg",
          batchNumber: "BATCH-A1",
          expiryDate: "2027-01-01",
          quantity: "10",
          unit: "tablets",
        },
        referenceDate: "2026-06-01",
      }).status
    ).toBe("mismatch");

    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: {
          medicineName: "Amoxicillin",
          strength: "500mg",
          batchNumber: "WRONG-BATCH",
          expiryDate: "2027-01-01",
          quantity: "10",
          unit: "tablets",
        },
        referenceDate: "2026-06-01",
      }).status
    ).toBe("mismatch");

    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: {
          medicineName: "Amoxicillin",
          strength: "500mg",
          batchNumber: "BATCH-A1",
          expiryDate: "2027-01-01",
          quantity: "25",
          unit: "tablets",
        },
        referenceDate: "2026-06-01",
      }).status
    ).toBe("mismatch");
  });

  it("detects expired medicine and unavailable stock", () => {
    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: {
          medicineName: "Amoxicillin",
          strength: "500mg",
          batchNumber: "BATCH-A1",
          expiryDate: "2026-05-01",
          quantity: "10",
          unit: "tablets",
        },
        referenceDate: "2026-06-01",
      }).status
    ).toBe("expired");

    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: { medicineName: "Amoxicillin", quantity: "10" },
        inventoryEnabled: true,
        inventoryMapped: false,
        referenceDate: "2026-06-01",
      }).status
    ).toBe("unavailable");
  });

  it("never displays authorized_override before server confirmation and distinguishes override states", () => {
    // Reason entered without server confirmation -> remains mismatch + override_reason_entered
    const pendingRes = evaluatePharmacyVerification({
      expected: baseExpected,
      selected: {
        medicineName: "Amoxicillin",
        strength: "250mg",
        batchNumber: "BATCH-A1",
        expiryDate: "2027-01-01",
        quantity: "10",
        unit: "tablets",
      },
      overrideEligible: true,
      overrideReason: "Pharmacist verified 2x250mg equivalence",
      referenceDate: "2026-06-01",
    });
    expect(pendingRes.status).toBe("mismatch");
    expect(pendingRes.overrideStatus).toBe("override_reason_entered");

    // Rejected by server -> mismatch + override_rejected
    const rejectedRes = evaluatePharmacyVerification({
      expected: baseExpected,
      selected: {
        medicineName: "Amoxicillin",
        strength: "250mg",
        batchNumber: "BATCH-A1",
        expiryDate: "2027-01-01",
        quantity: "10",
        unit: "tablets",
      },
      overrideEligible: true,
      overrideState: "override_rejected",
      overrideReason: "Attempted override",
      referenceDate: "2026-06-01",
    });
    expect(rejectedRes.status).toBe("mismatch");
    expect(rejectedRes.overrideStatus).toBe("override_rejected");

    // Server confirmed -> authorized_override
    expect(
      evaluatePharmacyVerification({
        expected: baseExpected,
        selected: {
          medicineName: "Amoxicillin",
          strength: "250mg",
          batchNumber: "BATCH-A1",
          expiryDate: "2027-01-01",
          quantity: "10",
          unit: "tablets",
        },
        overrideEligible: true,
        overrideState: "override_authorized",
        overrideReason: "Pharmacist verified 2x250mg equivalence",
        referenceDate: "2026-06-01",
      }).status
    ).toBe("authorized_override");

    const html = renderToStaticMarkup(
      <PharmacyComparisonCard
        expected={baseExpected}
        selected={{
          medicineName: "Amoxicillin",
          strength: "500mg",
          form: "capsule",
          sku: "AMOX-500",
          scannedBarcode: "8901234567890",
          batchNumber: "BATCH-A1",
          expiryDate: "2027-06-01",
          quantity: "10",
          unit: "tablets",
        }}
        referenceDate="2026-06-01"
      />
    );
    expect(html).toContain("Verified match");
  });
});
