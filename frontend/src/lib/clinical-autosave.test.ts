import { describe, expect, it } from "vitest";

/**
 * Mirrors the revision-tracked autosave state machine in
 * src/app/staff/doctor/consultation/[encounterId]/page.tsx
 */
function createAutosaveTracker(initialEncounterId: string) {
  let activeEncounterId = initialEncounterId;
  let localRevision = 0;
  let dirty = false;
  let saveState: "idle" | "saving" | "saved" | "error" = "idle";

  return {
    editText() {
      localRevision += 1;
      dirty = true;
    },
    switchEncounter(nextId: string) {
      activeEncounterId = nextId;
      localRevision += 1;
      dirty = false;
      saveState = "idle";
    },
    beginSave() {
      const targetEncounterId = activeEncounterId;
      const saveRev = localRevision;
      saveState = "saving";
      return () => {
        if (targetEncounterId !== activeEncounterId) return;
        if (localRevision === saveRev) {
          dirty = false;
          saveState = "saved";
        } else {
          // Newer edits occurred while save was in flight: MUST stay dirty
          dirty = true;
          saveState = "idle";
        }
      };
    },
    snapshot() {
      return { dirty, saveState, localRevision, activeEncounterId };
    },
  };
}

describe("clinical autosave race protection", () => {
  it("keeps dirty=true when text B is typed while text A save is in flight", () => {
    const tracker = createAutosaveTracker("enc-1");
    tracker.editText(); // text A
    const finishSaveA = tracker.beginSave();
    tracker.editText(); // text B while save A in flight
    finishSaveA();

    expect(tracker.snapshot().dirty).toBe(true);
    expect(tracker.snapshot().saveState).not.toBe("saved");

    const finishSaveB = tracker.beginSave();
    finishSaveB();
    expect(tracker.snapshot().dirty).toBe(false);
    expect(tracker.snapshot().saveState).toBe("saved");
  });

  it("ignores stale save response after switching patient/encounter", () => {
    const tracker = createAutosaveTracker("enc-1");
    tracker.editText();
    const finishSaveEnc1 = tracker.beginSave();
    tracker.switchEncounter("enc-2");
    finishSaveEnc1();

    expect(tracker.snapshot().activeEncounterId).toBe("enc-2");
    expect(tracker.snapshot().dirty).toBe(false);
    expect(tracker.snapshot().saveState).toBe("idle");
  });
});
