# SAYVIA Workflow Test Scenarios

1. **Patient Voice/Text Booking → Check-In → Doctor → Pharmacy → Billing**:
   Book slot at `/kiosk` or `/assistant`, capture tracking reference, check in, start encounter as Doctor, approve prescription, verify & dispense as Pharmacist (with independent pack verification), collect test payment as Cashier/Billing, verify Admin overview metrics.
2. **Returning Patient Medical File**: Book second visit for existing patient and verify previous encounters/allergies/prescriptions persist.
3. **Doctor → Laboratory → Billing**: Order lab test, collect specimen, enter results, verify as independent reviewer, release PDF, verify invoice charge.
4. **Rescheduling & Cancellation**: Reschedule/cancel appointment and verify slot release, queue update, and notification suppression.
5. **Partial Dispensing & Inventory Reconciliation**: Dispense partial quantity, verify remaining quantity and reservation/balance math.
6. **Interrupted Payment & Reconciliation**: Create pending test payment, run reconciliation/webhook, verify zero duplicate ledger entries.
7. **AI Provider Failover**: Simulate primary LLM failure/429 and verify fallback to backup/deterministic provider.
8. **Multi-Hospital Isolation**: Switch `X-Hospital-ID` between Hospital A and Hospital B and verify zero cross-hospital data leakage.
