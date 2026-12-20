import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiFetch, ApiError, getApiBaseUrl, readCsrfToken } from "./client";
import { getHospitalInfo } from "./hospital.service";
import { registerPatient, searchPatients } from "./patient.service";
import { bookAppointment } from "./appointment.service";
import { login } from "./auth.service";

describe("VoiceCare API Client & Services Layer", () => {
  beforeEach(() => {
    vi.stubEnv("API_BASE_URL", "http://backend.voicecare.local:8000");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("resolves base URL correctly", () => {
    expect(getApiBaseUrl()).toBe("http://backend.voicecare.local:8000");
  });

  it("injects X-Hospital-ID header and handles JSON responses", async () => {
    const mockData = { role: "hospital_admin", hospital_id: "11111111-1111-4111-8111-111111111111" };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockData), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await apiFetch("/api/v1/staff/dashboard", {
      hospitalId: "11111111-1111-4111-8111-111111111111",
    });

    expect(result).toEqual(mockData);
    expect(fetchMock).toHaveBeenCalledWith(
      "http://backend.voicecare.local:8000/api/v1/staff/dashboard",
      expect.objectContaining({
        credentials: "include",
        headers: expect.objectContaining({
          "X-Hospital-ID": "11111111-1111-4111-8111-111111111111",
          Accept: "application/json",
        }),
      }),
    );
  });

  it("fetches hospital info via getHospitalInfo", async () => {
    const mockHospital = {
      hospital_id: "11111111-1111-4111-8111-111111111111",
      name: "VoiceCare Demo Hospital",
      address: "Demo Campus",
      phone: "+91-00000-00000",
      opening_hours: "09:00-17:00",
      timezone: "Asia/Kolkata",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockHospital), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const info = await getHospitalInfo("http://backend.voicecare.local:8000");
    expect(info.name).toBe("VoiceCare Demo Hospital");
    expect(fetchMock).toHaveBeenCalledWith(
      "http://backend.voicecare.local:8000/api/v1/hospital-info",
      expect.any(Object),
    );
  });

  it("injects CSRF token for mutating state requests", async () => {
    // Stub document cookie
    vi.stubGlobal("document", {
      cookie: "voicecare_session=token123; voicecare_csrf=secret-csrf-token-xyz",
    });

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    expect(readCsrfToken()).toBe("secret-csrf-token-xyz");

    await apiFetch("/api/v1/staff/appointments", {
      method: "POST",
      body: JSON.stringify({ slot_id: "slot-1" }),
      hospitalId: "11111111-1111-4111-8111-111111111111",
    });

    expect(fetchMock).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({
          "X-CSRF-Token": "secret-csrf-token-xyz",
          "X-Hospital-ID": "11111111-1111-4111-8111-111111111111",
          "Content-Type": "application/json",
        }),
      }),
    );
  });

  it("handles 409 Conflict with structured ApiError", async () => {
    const errorBody = {
      detail: {
        code: "POSSIBLE_DUPLICATE_PATIENT",
        message: "A patient with this normalized identity already exists.",
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(errorBody), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(
      registerPatient(
        {
          full_name: "Rajesh Shah",
          date_of_birth: "1984-05-12",
          gender: "male",
          mobile_number: "+919825102030",
        },
        "11111111-1111-4111-8111-111111111111",
      ),
    ).rejects.toThrow("A patient with this normalized identity already exists.");
  });

  it("handles 409 SLOT_UNAVAILABLE during appointment booking", async () => {
    const errorBody = {
      detail: {
        code: "SLOT_UNAVAILABLE",
        message: "The requested appointment slot is no longer available.",
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(errorBody), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    try {
      await bookAppointment(
        {
          patient_id: "p1",
          department_id: "d1",
          doctor_id: "doc1",
          slot_id: "slot1",
        },
        "11111111-1111-4111-8111-111111111111",
      );
      expect.fail("Should have thrown ApiError");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(409);
      expect(apiErr.code).toBe("SLOT_UNAVAILABLE");
      expect(apiErr.message).toBe("The requested appointment slot is no longer available.");
    }
  });

  it("searches patients with hospital context", async () => {
    const mockList = [{ patient_id: "p1", full_name: "Rajesh", date_of_birth: "1980-01-01", masked_mobile_number: "••••1234", status: "active", created_at: "2026-01-01T00:00:00Z" }];
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockList), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const patients = await searchPatients({ name: "Rajesh" }, "11111111-1111-4111-8111-111111111111");
    expect(patients).toHaveLength(1);
    expect(patients[0].masked_mobile_number).toBe("••••1234");
  });

  it("handles nullable date_of_birth for unverified voice walk-in patients", async () => {
    const mockList = [{ patient_id: "p2", full_name: "Voice Walkin", date_of_birth: null, masked_mobile_number: "••••9999", status: "active", created_at: "2026-01-01T00:00:00Z" }];
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockList), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const patients = await searchPatients({ name: "Voice" }, "11111111-1111-4111-8111-111111111111");
    expect(patients).toHaveLength(1);
    expect(patients[0].date_of_birth).toBeNull();
  });

  it("invokes login without CSRF header (initial login)", async () => {
    const mockIdentity = {
      user_id: "u-dev",
      display_name: "VoiceCare Local Developer",
      email: "developer@example.invalid",
      memberships: [
        {
          membership_id: "m-dev",
          hospital_id: "11111111-1111-4111-8111-111111111111",
          hospital_name: "VoiceCare Demo Hospital",
          role: "hospital_admin",
          is_active: true,
        },
      ],
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockIdentity), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const identity = await login("admin@example.com", "StrongAdminPass123!");
    expect(identity.display_name).toBe("VoiceCare Local Developer");
    expect(identity.memberships[0].role).toBe("hospital_admin");
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/auth/login"),
      expect.objectContaining({ method: "POST" }),
    );
  });
});
