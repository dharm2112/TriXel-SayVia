/**
 * FE-01: Same-origin runtime API proxy.
 *
 * Mounts at /api/v1/[...path] so the browser sends the
 * voicecare_session cookie (path="/api/v1") automatically.
 *
 * API_BASE_URL is read at request time (server-side) so it is never
 * baked into the client bundle and can be changed without a rebuild.
 */

import { type NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** Headers forwarded from the browser to the upstream backend. */
const FORWARDED_REQUEST_HEADERS = [
  "content-type",
  "accept",
  "cookie",
  "x-hospital-id",
  "x-csrf-token",
  "x-voice-session",
  "x-tracking-session",
  "idempotency-key",
  "authorization",
] as const;

/** Headers forwarded from the upstream backend to the browser. */
const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "content-length",
  "set-cookie",
  "cache-control",
  "x-request-id",
] as const;

/** Maximum wait for the upstream backend (ms). */
const UPSTREAM_TIMEOUT_MS = 30_000;

function buildUpstreamUrl(
  apiBaseUrl: string,
  segments: string[],
  searchParams: URLSearchParams,
): URL | null {
  // Reject path-traversal attempts (including URL-encoded segments)
  for (const segment of segments) {
    let decoded = segment;
    try {
      decoded = decodeURIComponent(segment);
    } catch {
      return null;
    }
    if (decoded === ".." || decoded.includes("..") || decoded.includes("\\") || decoded.includes("/")) {
      return null;
    }
  }
  const joined = segments.join("/");
  if (joined.startsWith("/")) return null;

  const base = new URL(apiBaseUrl);
  const url = new URL(`/api/v1/${joined}`, base);
  if (url.origin !== base.origin || !url.pathname.startsWith("/api/v1/")) {
    return null;
  }
  // Forward original query parameters
  searchParams.forEach((value, key) => url.searchParams.append(key, value));
  return url;
}

async function proxyRequest(
  request: NextRequest,
  segments: string[],
): Promise<NextResponse> {
  const apiBaseUrl = process.env.API_BASE_URL;
  if (!apiBaseUrl) {
    return NextResponse.json(
      { error: "API not configured" },
      { status: 503 },
    );
  }

  // request.nextUrl is Next.js-specific; fall back to URL parsing for
  // compatibility with plain Request objects (e.g. in vitest).
  const searchParams =
    "nextUrl" in request && request.nextUrl instanceof URL
      ? (request.nextUrl as URL).searchParams
      : new URL(request.url).searchParams;

  const upstreamUrl = buildUpstreamUrl(apiBaseUrl, segments, searchParams);
  if (!upstreamUrl) {
    return NextResponse.json({ error: "Invalid path" }, { status: 400 });
  }

  // Forward safe request headers
  const forwardedHeaders: Record<string, string> = {};
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) forwardedHeaders[name] = value;
  }

  // Forward body verbatim (preserves binary audio for /transcribe)
  let body: ArrayBuffer | null = null;
  if (request.method !== "GET" && request.method !== "HEAD") {
    body = await request.arrayBuffer();
  }

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(upstreamUrl, {
      method: request.method,
      headers: forwardedHeaders,
      body: body !== null && body.byteLength > 0 ? body : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      return NextResponse.json(
        { error: "Upstream timeout" },
        { status: 504 },
      );
    }
    console.error("[proxy] upstream fetch error", error);
    return NextResponse.json(
      { error: "Upstream unavailable" },
      { status: 502 },
    );
  }

  // Stream response body back verbatim (preserves binary audio for /synthesize)
  const responseHeaders = new Headers();
  for (const name of FORWARDED_RESPONSE_HEADERS) {
    // set-cookie may appear multiple times; getSetCookie() handles that
    if (name === "set-cookie") {
      const setCookieValues = upstreamResponse.headers.getSetCookie?.() ?? [];
      for (const v of setCookieValues) {
        responseHeaders.append("set-cookie", v);
      }
    } else {
      const value = upstreamResponse.headers.get(name);
      if (value !== null) responseHeaders.set(name, value);
    }
  }

  return new NextResponse(upstreamResponse.body, {
    status: upstreamResponse.status,
    statusText: upstreamResponse.statusText,
    headers: responseHeaders,
  });
}

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function PUT(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}

export async function HEAD(
  request: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  return proxyRequest(request, (await params).path);
}
