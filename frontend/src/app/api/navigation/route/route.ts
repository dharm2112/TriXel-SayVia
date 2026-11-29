import { NextResponse } from "next/server";

import {
  RouteRequestSchema,
  RouteResponseSchema,
} from "@/lib/directory";
import { fetchWithTimeout } from "@/lib/fetch-utils";

export async function POST(request: Request) {
  const parsedBody = RouteRequestSchema.safeParse(await request.json().catch(() => null));
  if (!parsedBody.success) {
    return NextResponse.json(
      { message: "Choose a valid starting point and destination." },
      { status: 400 },
    );
  }

  const apiBaseUrl = process.env.API_BASE_URL;
  if (!apiBaseUrl) {
    return NextResponse.json(
      { message: "Route information is not configured." },
      { status: 503 },
    );
  }

  let response: Response;
  try {
    response = await fetchWithTimeout(new URL("/api/v1/navigation/routes", apiBaseUrl), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsedBody.data),
      cache: "no-store",
    });
  } catch (error) {
    console.error("Could not retrieve a configured hospital route.", error);
    return NextResponse.json(
      { message: "Route information is temporarily unavailable." },
      { status: 503 },
    );
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const message =
      typeof body === "object" &&
      body !== null &&
      "detail" in body &&
      typeof body.detail === "object" &&
      body.detail !== null &&
      "message" in body.detail &&
      typeof body.detail.message === "string"
        ? body.detail.message
        : "No configured route is available.";
    return NextResponse.json({ message }, { status: response.status });
  }

  const route = RouteResponseSchema.safeParse(await response.json());
  if (!route.success) {
    console.error("Hospital route response did not match the expected format.");
    return NextResponse.json(
      { message: "Route information is temporarily unavailable." },
      { status: 502 },
    );
  }

  return NextResponse.json(route.data);
}
