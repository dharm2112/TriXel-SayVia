import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "./route";

const routeResponse = {
  steps: [
    {
      location_id: "44444444-4444-4444-8444-444444444441",
      location_name: "Demo Main Entrance",
      floor_name: "Ground floor (demo map)",
      distance_from_previous_meters: 0,
    },
  ],
  total_distance_meters: 0,
  accessible_only: true,
};

function createRequest(body: unknown): Request {
  return new Request("http://localhost/api/navigation/route", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("POST /api/navigation/route", () => {
  it("proxies validated route requests and validates the response", async () => {
    vi.stubEnv("API_BASE_URL", "http://backend:8000");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(routeResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest({
        origin_location_id: "44444444-4444-4444-8444-444444444441",
        destination_location_id: "44444444-4444-4444-8444-444444444441",
        accessible_only: true,
      }),
    );

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(routeResponse);
    expect(fetchMock).toHaveBeenCalledWith(
      new URL("/api/v1/navigation/routes", "http://backend:8000"),
      expect.objectContaining({ method: "POST", cache: "no-store" }),
    );
  });

  it("rejects malformed input without contacting the backend", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(createRequest({ origin_location_id: "invalid" }));

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does not turn a backend error into a successful route", async () => {
    vi.stubEnv("API_BASE_URL", "http://backend:8000");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: { code: "ROUTE_NOT_FOUND", message: "No configured route is available." },
          }),
          { status: 404, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    const response = await POST(
      createRequest({
        origin_location_id: "44444444-4444-4444-8444-444444444441",
        destination_location_id: "44444444-4444-4444-8444-444444444446",
        accessible_only: true,
      }),
    );

    expect(response.status).toBe(404);
    expect(await response.json()).toEqual({ message: "No configured route is available." });
  });
});
