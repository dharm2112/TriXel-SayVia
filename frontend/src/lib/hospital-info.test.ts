import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchWithTimeout } from "./fetch-utils";
import { getHospitalInfo } from "./hospital-info";

const hospitalResponse = {
  hospital_id: "11111111-1111-4111-8111-111111111111",
  name: "VoiceCare Demo Hospital",
  address: "Demo Campus, Ahmedabad, Gujarat, India",
  phone: "+91-00000-00000",
  opening_hours: "Monday-Friday, 09:00-17:00 (demo only)",
  timezone: "Asia/Kolkata",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("getHospitalInfo", () => {
  it("returns validated hospital information from the API", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(hospitalResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await getHospitalInfo("http://backend:8000");

    expect(result.name).toBe("VoiceCare Demo Hospital");
    expect(fetchMock).toHaveBeenCalledWith(
      new URL("/api/v1/hospital-info", "http://backend:8000"),
      expect.objectContaining({ cache: "no-store", signal: expect.any(AbortSignal) }),
    );
  });

  it("aborts stalled requests when fetchWithTimeout expires", async () => {
    vi.useFakeTimers();
    try {
      vi.stubGlobal(
        "fetch",
        vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
          return new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () => {
              reject(init.signal?.reason ?? new Error("Aborted"));
            });
          });
        }),
      );

      const pending = fetchWithTimeout("http://backend:8000/api/v1/hospital-info", {}, 50);
      const assertion = expect(pending).rejects.toThrow("Request timed out after 50ms.");
      await vi.advanceTimersByTimeAsync(50);
      await assertion;
    } finally {
      vi.useRealTimers();
    }
  });

  it("reports an API error instead of returning success-shaped data", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 503 })));

    await expect(getHospitalInfo("http://backend:8000")).rejects.toThrow(
      "Hospital information request failed with status 503.",
    );
  });

  it("rejects malformed hospital information", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ name: "Incomplete hospital" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(getHospitalInfo("http://backend:8000")).rejects.toThrow(
      "Hospital information response did not match the expected format.",
    );
  });
});
