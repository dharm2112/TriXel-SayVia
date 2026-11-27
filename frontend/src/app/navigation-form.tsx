"use client";

import { useState } from "react";

import {
  RouteResponseSchema,
  type Location,
  type NavigationRoute,
} from "@/lib/directory";

export function NavigationForm({ locations }: { locations: Location[] }) {
  const [route, setRoute] = useState<NavigationRoute | null>(null);
  const [message, setMessage] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  async function submitRoute(formData: FormData) {
    const originId = String(formData.get("origin") ?? "");
    const destinationId = String(formData.get("destination") ?? "");
    const accessibleOnly = formData.get("accessibleOnly") === "on";

    if (!originId || !destinationId) {
      setRoute(null);
      setMessage("Select both a starting point and destination.");
      return;
    }

    if (originId === destinationId) {
      setRoute(null);
      setMessage("Choose a destination different from the starting point.");
      return;
    }

    setIsLoading(true);
    setRoute(null);
    setMessage("");

    try {
      const response = await fetch("/api/navigation/route", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          origin_location_id: originId,
          destination_location_id: destinationId,
          accessible_only: accessibleOnly,
        }),
      });
      const body: unknown = await response.json();

      if (!response.ok) {
        const errorMessage =
          typeof body === "object" &&
          body !== null &&
          "message" in body &&
          typeof body.message === "string"
            ? body.message
            : "No configured route is available.";
        setMessage(errorMessage);
        return;
      }

      const result = RouteResponseSchema.safeParse(body);
      if (!result.success) {
        setMessage("Route information is temporarily unavailable.");
        return;
      }
      setRoute(result.data);
    } catch (error) {
      console.error("Could not request hospital route.", error);
      setMessage("Route information is temporarily unavailable.");
    } finally {
      setIsLoading(false);
    }
  }

  return (
    <section className="content-card" aria-labelledby="navigation-title">
      <h2 id="navigation-title">Find a route</h2>
      <p className="section-description">
        Choose your starting point and destination on the fictional ground-floor map.
      </p>
      <form
        className="route-form"
        aria-label="Hospital route"
        onSubmit={(event) => {
          event.preventDefault();
          void submitRoute(new FormData(event.currentTarget));
        }}
      >
        <label>
          Starting point
          <select name="origin" required defaultValue="">
            <option value="" disabled>
              Select a starting point
            </option>
            {locations.map((location) => (
              <option key={location.location_id} value={location.location_id}>
                {location.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Destination
          <select name="destination" required defaultValue="">
            <option value="" disabled>
              Select a destination
            </option>
            {locations.map((location) => (
              <option key={location.location_id} value={location.location_id}>
                {location.name}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox-label">
          <input type="checkbox" name="accessibleOnly" />
          Prefer accessible routes
        </label>
        <button type="submit" disabled={isLoading || locations.length < 2}>
          {isLoading ? "Finding route…" : "Show route"}
        </button>
      </form>

      {message && (
        <p className="status-message" role="status">
          {message}
        </p>
      )}

      {route && (
        <div className="route-result" aria-live="polite">
          <p>
            Configured route: <strong>{route.total_distance_meters} m</strong>
            {route.accessible_only ? " · accessible edges only" : ""}
          </p>
          <svg
            className="route-map"
            viewBox="0 0 600 360"
            role="img"
            aria-label="Schematic map with the selected route highlighted"
          >
            {route.steps.length > 1 && (
              <polyline
                points={route.steps
                  .map((step) => {
                    const location = locations.find(
                      (item) => item.location_id === step.location_id,
                    );
                    return location ? `${location.x * 25 + 50},${location.y * 25 + 50}` : "";
                  })
                  .filter(Boolean)
                  .join(" ")}
                fill="none"
                stroke="#14796f"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth="8"
              />
            )}
            {locations.map((location) => {
              const isOnRoute = route.steps.some(
                (step) => step.location_id === location.location_id,
              );
              return (
                <g key={location.location_id}>
                  <circle
                    cx={location.x * 25 + 50}
                    cy={location.y * 25 + 50}
                    r="10"
                    fill={isOnRoute ? "#14796f" : "#b4cbc7"}
                  />
                  <text
                    x={location.x * 25 + 65}
                    y={location.y * 25 + 55}
                    className="map-label"
                  >
                    {location.name}
                  </text>
                </g>
              );
            })}
          </svg>
          <p className="map-caption">Schematic demo map; distances are sample data.</p>
          <ol>
            {route.steps.map((step, index) => (
              <li key={step.location_id}>
                <span>{step.location_name}</span>
                {index > 0 && (
                  <small>{step.distance_from_previous_meters} m from previous point</small>
                )}
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}
