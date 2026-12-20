import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

export interface PublicQueueStatus {
  queue_entry_id: string;
  appointment_id: string | null;
  token_number: string;
  status: string;
  queue_date: string;
  current_serving_token: string | null;
  patients_ahead: number;
  estimated_wait_minutes: number;
  doctor_name: string;
  doctor_specialty?: string;
  department_name: string;
  starts_at: string | null;
}

export interface QueueWsSnapshot {
  event: string;
  hospital_id?: string;
  doctor_id?: string | null;
  queue_date: string;
  current_serving_token: string | null;
  waiting_count: number;
  is_paused?: boolean;
  delay_minutes?: number;
  seq?: number;
  timestamp?: string;
}

export interface StaffQueueEntry {
  queue_entry_id: string;
  appointment_id: string | null;
  patient_id: string;
  patient_name: string;
  doctor_id: string;
  doctor_name: string;
  doctor_specialty?: string;
  department_name: string;
  queue_date: string;
  token_number: string;
  token_sequence: number;
  status: string;
  starts_at: string | null;
  checked_in_at?: string | null;
  called_at: string | null;
  serving_started_at?: string | null;
}

export interface StaffQueueListResponse {
  queue_date: string;
  current_serving_token: string | null;
  waiting_count: number;
  is_paused?: boolean;
  delay_minutes?: number;
  entries: StaffQueueEntry[];
}

export async function fetchPublicQueueStatus(params: {
  tokenNumber?: string;
  appointmentId?: string;
}): Promise<PublicQueueStatus> {
  const qs = new URLSearchParams();
  if (params.tokenNumber) qs.set("token_number", params.tokenNumber.trim().toUpperCase());
  if (params.appointmentId) qs.set("appointment_id", params.appointmentId);

  const res = await fetchWithTimeout(
    `/api/v1/queue/status?${qs.toString()}`,
    { cache: "no-store" },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
    throw new Error(body?.detail?.message || `Queue lookup failed (${res.status})`);
  }
  return (await res.json()) as PublicQueueStatus;
}

export function connectQueueWebSocket(
  onMessage: (snapshot: QueueWsSnapshot) => void,
  options?: {
    doctorId?: string | null;
    wsTicket?: string | null;
    getWsTicket?: (() => Promise<string | null>) | null;
    trackingSession?: string | null;
    onStatusChange?: (status: "connected" | "reconnecting" | "polling") => void;
  },
): () => void {
  if (typeof window === "undefined" || typeof WebSocket === "undefined") {
    return () => {};
  }
  const explicitWs = process.env.NEXT_PUBLIC_WS_BASE_URL;
  const baseWs = explicitWs
    ? `${explicitWs.replace(/\/$/, "")}/api/v1/ws/queue`
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.hostname}:8000/api/v1/ws/queue`;

  let socket: WebSocket | null = null;
  let closed = false;
  let attempt = 0;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let heartbeatTimer: ReturnType<typeof setInterval> | null = null;

  const stopTimers = () => {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer);
      heartbeatTimer = null;
    }
  };

  const connect = async () => {
    if (closed) return;
    try {
      const qs = new URLSearchParams();
      if (options?.doctorId) qs.set("doctor_id", options.doctorId);
      let activeTicket = options?.wsTicket ?? null;
      if (options?.getWsTicket) {
        activeTicket = await options.getWsTicket().catch(() => null);
        if (closed) return;
        if (!activeTicket) {
          options?.onStatusChange?.("polling");
          return;
        }
      }
      if (activeTicket) qs.set("ws_ticket", activeTicket);
      const wsUrl = qs.toString() ? `${baseWs}?${qs.toString()}` : baseWs;

      socket = new WebSocket(wsUrl);
      socket.onopen = () => {
        attempt = 0;
        if (options?.trackingSession && !activeTicket && socket?.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ type: "auth", tracking_session: options.trackingSession }));
        }
        options?.onStatusChange?.("connected");
        heartbeatTimer = setInterval(() => {
          try {
            if (socket?.readyState === WebSocket.OPEN) {
              socket.send("ping");
            }
          } catch {
            // Ignore heartbeat send error
          }
        }, 25000);
      };
      socket.onmessage = (event) => {
        try {
          const parsed = JSON.parse(String(event.data)) as QueueWsSnapshot;
          if (parsed && parsed.event === "queue.updated") {
            onMessage(parsed);
          }
        } catch {
          // Ignore malformed WS frame
        }
      };
      socket.onclose = () => {
        stopTimers();
        if (closed) return;
        attempt += 1;
        options?.onStatusChange?.(attempt >= 3 ? "polling" : "reconnecting");
        const delayMs = Math.min(15000, 1000 * 2 ** Math.min(attempt, 4));
        reconnectTimer = setTimeout(() => {
          void connect();
        }, delayMs);
      };
      socket.onerror = () => {
        // onclose handles reconnect
      };
    } catch {
      options?.onStatusChange?.("polling");
    }
  };

  void connect();

  return () => {
    closed = true;
    stopTimers();
    try {
      socket?.close();
    } catch {
      // Ignore close errors
    }
  };
}
