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
  queue_date: string;
  current_serving_token: string | null;
  waiting_count: number;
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
  called_at: string | null;
}

export interface StaffQueueListResponse {
  queue_date: string;
  current_serving_token: string | null;
  waiting_count: number;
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
): () => void {
  if (typeof window === "undefined" || typeof WebSocket === "undefined") {
    return () => {};
  }
  const explicitWs = process.env.NEXT_PUBLIC_WS_BASE_URL;
  const wsUrl = explicitWs
    ? `${explicitWs.replace(/\/$/, "")}/api/v1/ws/queue`
    : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.hostname}:8000/api/v1/ws/queue`;

  let socket: WebSocket | null = null;
  try {
    socket = new WebSocket(wsUrl);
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
  } catch {
    return () => {};
  }

  return () => {
    try {
      socket?.close();
    } catch {
      // Ignore close errors
    }
  };
}
