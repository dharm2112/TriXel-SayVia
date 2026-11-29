/**
 * FE-03: Tests for real navigation route fetching & schema validation.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchNavigationRoute, NavigationRouteError } from "./directory";

const ORIGIN_ID = "44444444-4444-4444-8444-444444444441";
const DEST_ID = "44444444-4444-4444-8444-444444444446";

const validRoute = {
  steps: [
    {
      location_id: ORIGIN_ID,
      location_name: "Demo Main Entrance",
      floor_name: "Ground floor",
      distance_from_previous_meters: 0,
    },
    {
      location_id: DEST_ID,
      location_name: "Cardiology Clinic",
      floor_name: "Ground floor",
      distance_from_previous_meters: 45,
    },
  ],
  total_distance_meters: 45,
  accessible_only: true,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("FE-03: fetchNavigationRoute", () => {
  it("posts validated request and returns schema-validated route", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(validRoute), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const route = await fetchNavigationRoute({
      origin_location_id: ORIGIN_ID,
      destination_location_id: DEST_ID,
      accessible_only: true,
    });

    expect(route).toEqual(validRoute);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/navigation/route",
      expect.objectContaining({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: expect.any(AbortSignal),
      }),
    );
  });

  it("rejects non-UUID inputs without contacting the API", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      fetchNavigationRoute({
        origin_location_id: "not-a-uuid",
        destination_location_id: DEST_ID,
        accessible_only: false,
      }),
    ).rejects.toThrow(NavigationRouteError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("surfaces backend error message on 404 instead of falling back to mock data", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ message: "No accessible route is available." }),
          { status: 404, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    await expect(
      fetchNavigationRoute({
        origin_location_id: ORIGIN_ID,
        destination_location_id: DEST_ID,
        accessible_only: true,
      }),
    ).rejects.toThrow("No accessible route is available.");
  });

  it("rejects malformed 200 responses that fail RouteResponseSchema", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ steps: "invalid" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(
      fetchNavigationRoute({
        origin_location_id: ORIGIN_ID,
        destination_location_id: DEST_ID,
        accessible_only: false,
      }),
    ).rejects.toThrow("Route information is temporarily unavailable.");
  });

  it("surfaces temporary unavailability on network failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("ECONNREFUSED")));

    await expect(
      fetchNavigationRoute({
        origin_location_id: ORIGIN_ID,
        destination_location_id: DEST_ID,
        accessible_only: false,
      }),
    ).rejects.toThrow("Route information is temporarily unavailable.");
  });

  it("propagates AbortError when caller cancels in-flight request", async () => {
    const controller = new AbortController();
    controller.abort();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new DOMException("Aborted", "AbortError")),
    );

    await expect(
      fetchNavigationRoute({
        origin_location_id: ORIGIN_ID,
        destination_location_id: DEST_ID,
        accessible_only: false,
        signal: controller.signal,
      }),
    ).rejects.toMatchObject({ name: "AbortError" });
  });
});
