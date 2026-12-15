// Read-only client for the event calendar API (#735-#738):
//   GET /api/research/events/upcoming       calendar, countdown, decision warning
//   GET /api/research/events/announcements  Binance announcements (best-effort)
//   GET /api/research/events/reactions      forward event-reaction log summary
// Never throws: every read resolves to { ok, body } or { ok: false, text }.
// An API built before #735 has no such route (a bare 404, or 421 from the
// Docker gate): that reads as "not available yet".
import { API_ORIGIN } from "./runtime-config.mjs";

const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
export const EVENTS_PATH = "/api/research/events";

export async function readEvents(fetcher, path, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined && value !== null).map(([key, value]) => [key, String(value)]));
  const url = `${API_ORIGIN}${EVENTS_PATH}/${path}${query.size ? `?${query}` : ""}`;
  let response;
  try {
    response = await fetcher(url, { method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" } });
  } catch {
    return { ok: false, status: 0, code: null, text: "not available — the local research API is unreachable" };
  }
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (response.ok && body && typeof body === "object") return { ok: true, status: response.status, body };
  const code = typeof body?.code === "string" && CODE.test(body.code) ? body.code : null;
  if ((response.status === 404 && !code) || (response.status === 421 && code === "LOCAL_HOST_REQUIRED")) {
    return { ok: false, status: response.status, code, text: "not available yet (the local API serves no events route until it is rebuilt)" };
  }
  const detail = typeof body?.detail === "string" ? ` — ${body.detail}` : "";
  return { ok: false, status: response.status, code, text: `unavailable — ${code ?? `HTTP ${response.status}`}${detail}` };
}
