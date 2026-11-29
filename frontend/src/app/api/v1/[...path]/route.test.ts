/**
 * FE-01: Tests for the same-origin runtime API proxy at
 * /api/v1/[...path]/route.ts
 *
 * Runs in the vitest node environment (no DOM / Next.js runtime).
 * We mock globalThis.fetch and AbortSignal.timeout so the route
 * handler can be imported and called directly.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// ── helpers ──────────────────────────────────────────────────────────────────

function makeRequest(
  method: string,
  path: string[],
  options: {
    headers?: Record<string, string>;
    body?: string | Buffer;
    searchParams?: Record<string, string>;
  } = {},
): Request {
  const url = new URL(
    `/api/v1/${path.join("/")}`,
    "http://localhost:3000",
  );
  if (options.searchParams) {
    for (const [k, v] of Object.entries(options.searchParams)) {
      url.searchParams.set(k, v);
    }
  }
  const bodyInit: BodyInit | undefined =
    method !== "GET" && method !== "HEAD" && options.body !== undefined
      ? typeof options.body === "string"
        ? options.body
        : Uint8Array.from(options.body)
      : undefined;
  return new Request(url, {
    method,
    headers: options.headers ?? {},
    body: bodyInit,
  });
}

type NextParams = { params: Promise<{ path: string[] }> };

function makeParams(path: string[]): NextParams {
  return { params: Promise.resolve({ path }) };
}

function makeUpstreamResponse(
  options: {
    status?: number;
    statusText?: string;
    contentType?: string;
    body?: string | Buffer;
    headers?: Record<string, string>;
  } = {},
): Response {
  const headers = new Headers({
    "content-type": options.contentType ?? "application/json",
    ...(options.headers ?? {}),
  });
  const bodyInit: BodyInit =
    options.body === undefined
      ? "{}"
      : typeof options.body === "string"
        ? options.body
        : Uint8Array.from(options.body);
  return new Response(bodyInit, {
    status: options.status ?? 200,
    statusText: options.statusText ?? "OK",
    headers,
  });
}

// ── module-level mock setup ───────────────────────────────────────────────────

const originalEnv = { ...process.env };
const mockFetch = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal("fetch", mockFetch);
  // Stub AbortSignal.timeout so the route doesn't throw in node
  vi.spyOn(AbortSignal, "timeout").mockReturnValue(new AbortController().signal);
});

afterEach(() => {
  vi.restoreAllMocks();
  process.env = { ...originalEnv };
  vi.resetModules();
});

// ── tests ─────────────────────────────────────────────────────────────────────

describe("GET /api/v1/[...path] — JSON forwarding", () => {
  it("forwards a GET and returns upstream JSON", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    mockFetch.mockResolvedValueOnce(
      makeUpstreamResponse({ body: JSON.stringify({ ok: true }) }),
    );

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["hospital-info"]);
    const res = await GET(req as never, makeParams(["hospital-info"]));

    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
    expect(mockFetch).toHaveBeenCalledOnce();
    const [calledUrl] = mockFetch.mock.calls[0];
    expect(calledUrl.toString()).toBe(
      "http://backend:8000/api/v1/hospital-info",
    );
  });

  it("forwards query parameters", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    mockFetch.mockResolvedValueOnce(makeUpstreamResponse());

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["voice", "sessions"], {
      searchParams: { language: "hi-IN" },
    });
    await GET(req as never, makeParams(["voice", "sessions"]));

    const [calledUrl] = mockFetch.mock.calls[0];
    expect(calledUrl.toString()).toContain("language=hi-IN");
  });
});

describe("POST /api/v1/[...path] — JSON body forwarding", () => {
  it("forwards a POST body and returns upstream response", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    const upstreamBody = JSON.stringify({ session_token: "abc123" });
    mockFetch.mockResolvedValueOnce(
      makeUpstreamResponse({ status: 201, body: upstreamBody }),
    );

    const { POST } = await import("./route");
    const req = makeRequest("POST", ["voice", "sessions"], {
      headers: { "content-type": "application/json" },
      body: "{}",
    });
    const res = await POST(req as never, makeParams(["voice", "sessions"]));

    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ session_token: "abc123" });
    // content-type forwarded to upstream
    const [, calledInit] = mockFetch.mock.calls[0];
    expect(
      (calledInit?.headers as Record<string, string>)?.["content-type"],
    ).toBe("application/json");
  });
});

describe("Binary audio pass-through", () => {
  it("forwards binary audio request body to /transcribe without corruption", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    const wavBytes = Buffer.from([82, 73, 70, 70, 1, 2, 3, 4]);
    mockFetch.mockResolvedValueOnce(
      makeUpstreamResponse({ body: JSON.stringify({ transcript: "hello" }) }),
    );

    const { POST } = await import("./route");
    const req = makeRequest("POST", ["voice", "transcribe"], {
      headers: { "content-type": "audio/wav" },
      body: wavBytes,
    });
    const res = await POST(req as never, makeParams(["voice", "transcribe"]));

    expect(res.status).toBe(200);
    const [, calledInit] = mockFetch.mock.calls[0];
    expect(
      (calledInit?.headers as Record<string, string>)?.["content-type"],
    ).toBe("audio/wav");
    expect(calledInit?.body).toBeInstanceOf(ArrayBuffer);
    expect(new Uint8Array(calledInit?.body as ArrayBuffer)).toEqual(
      new Uint8Array(wavBytes),
    );
  });

  it("returns binary audio body from upstream /synthesize", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    const wavBytes = Buffer.from([82, 73, 70, 70]); // 'RIFF'
    mockFetch.mockResolvedValueOnce(
      makeUpstreamResponse({
        contentType: "audio/wav",
        body: wavBytes,
      }),
    );

    const { POST } = await import("./route");
    const req = makeRequest("POST", ["voice", "synthesize"], {
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ text: "hello", language: "en-IN" }),
    });
    const res = await POST(req as never, makeParams(["voice", "synthesize"]));

    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("audio/wav");
    expect(new Uint8Array(await res.arrayBuffer())).toEqual(
      new Uint8Array(wavBytes),
    );
  });
});

describe("Set-Cookie forwarding", () => {
  it("forwards multiple Set-Cookie headers from upstream", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    const upstreamHeaders = new Headers({
      "content-type": "application/json",
    });
    upstreamHeaders.append(
      "set-cookie",
      "voicecare_session=abc; Path=/api/v1; HttpOnly; SameSite=Strict",
    );
    upstreamHeaders.append(
      "set-cookie",
      "voicecare_csrf=xyz; Path=/; SameSite=Strict",
    );
    const upstream = new Response("{}", {
      status: 200,
      headers: upstreamHeaders,
    });
    mockFetch.mockResolvedValueOnce(upstream);

    const { POST } = await import("./route");
    const req = makeRequest("POST", ["auth", "login"], { body: "{}" });
    const res = await POST(req as never, makeParams(["auth", "login"]));

    const setCookies = res.headers.getSetCookie();
    expect(setCookies).toHaveLength(2);
    expect(setCookies[0]).toContain("voicecare_session=abc");
    expect(setCookies[1]).toContain("voicecare_csrf=xyz");
  });
});

describe("Missing API_BASE_URL → 503", () => {
  it("returns 503 when API_BASE_URL is unset", async () => {
    delete process.env.API_BASE_URL;

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["hospital-info"]);
    const res = await GET(req as never, makeParams(["hospital-info"]));

    expect(res.status).toBe(503);
    expect(await res.json()).toMatchObject({ error: expect.any(String) });
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe("Upstream error forwarding", () => {
  it("forwards a 404 from upstream", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    mockFetch.mockResolvedValueOnce(
      makeUpstreamResponse({
        status: 404,
        body: JSON.stringify({ detail: "Not found" }),
      }),
    );

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["unknown-endpoint"]);
    const res = await GET(req as never, makeParams(["unknown-endpoint"]));

    expect(res.status).toBe(404);
  });

  it("forwards a 500 from upstream", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    mockFetch.mockResolvedValueOnce(
      makeUpstreamResponse({ status: 500, body: JSON.stringify({ detail: "oops" }) }),
    );

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["voice", "sessions"]);
    const res = await GET(req as never, makeParams(["voice", "sessions"]));

    expect(res.status).toBe(500);
  });
});

describe("Path traversal → 400", () => {
  it("rejects paths containing '..'", async () => {
    process.env.API_BASE_URL = "http://backend:8000";

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["..", "etc", "passwd"]);
    const res = await GET(req as never, makeParams(["..", "etc", "passwd"]));

    expect(res.status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it("rejects encoded path traversal segments", async () => {
    process.env.API_BASE_URL = "http://backend:8000";

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["%2e%2e", "etc", "passwd"]);
    const res = await GET(req as never, makeParams(["%2e%2e", "etc", "passwd"]));

    expect(res.status).toBe(400);
    expect(mockFetch).not.toHaveBeenCalled();
  });
});

describe("Upstream timeout → 504", () => {
  it("returns 504 when upstream times out", async () => {
    process.env.API_BASE_URL = "http://backend:8000";
    const timeoutError = new DOMException("signal timed out", "TimeoutError");
    mockFetch.mockRejectedValueOnce(timeoutError);

    const { GET } = await import("./route");
    const req = makeRequest("GET", ["hospital-info"]);
    const res = await GET(req as never, makeParams(["hospital-info"]));

    expect(res.status).toBe(504);
    expect(await res.json()).toMatchObject({ error: expect.any(String) });
  });
});
