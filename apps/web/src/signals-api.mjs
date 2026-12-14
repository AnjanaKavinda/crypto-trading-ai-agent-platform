// Read-only client for the signal-engine API (SE3, C-110):
//   GET /api/signals            latest signal per strategy/market/symbol/timeframe
//   GET /api/signals/{id}       one record with its full evidence
//   GET /api/signals/{id}/position  its SIMULATED position view (#733)
// Filters are allowlisted here before they reach the URL. Nothing here writes.
import { API_ORIGIN } from "./runtime-config.mjs";

export const SIGNAL_MARKETS = Object.freeze(["spot", "usdm"]);
export const SIGNAL_TIMEFRAMES = Object.freeze(["1h", "4h", "8h", "1d"]);
export const SIGNAL_STAGES = Object.freeze(["NOT_VALIDATED", "HISTORICAL_PASS", "FORWARD_TESTING", "FORWARD_PASS", "FAIL"]);
const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
const SYMBOL = /^[A-Z0-9]{2,20}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function signalsError(status, code) {
  const message = status === 404
    ? "No signal is recorded with this id."
    : status === 403
      ? "The signals API is only served in local research mode."
      : status === 422
        ? "The signals API rejected the filter or could not verify the stored evidence."
        : status >= 500
          ? "The local research API or its signal storage is unavailable."
          : "The local research API rejected this request.";
  const error = new Error(code ? `${message} [${code}]` : `${message} [HTTP ${status}]`);
  error.status = status;
  error.code = code ?? null;
  return error;
}

async function get(fetcher, path) {
  let response;
  try {
    response = await fetcher(`${API_ORIGIN}/api/signals${path}`, {
      method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" },
    });
  } catch {
    throw new Error("The local research API is unreachable.");
  }
  if (!response.ok) {
    let code = null;
    try {
      const problem = await response.json();
      if (typeof problem?.code === "string" && CODE.test(problem.code)) code = problem.code;
    } catch {
      // Unreadable problem bodies keep the generic message.
    }
    throw signalsError(response.status, code);
  }
  try {
    return await response.json();
  } catch {
    throw new Error("The local research API returned an unreadable response.");
  }
}

// Only known filter values are sent; anything else is dropped.
export function signalsQuery({ market, symbol, timeframe, stage, actionable } = {}) {
  const query = new URLSearchParams();
  if (SIGNAL_MARKETS.includes(market)) query.set("market", market);
  if (SYMBOL.test(symbol ?? "")) query.set("symbol", symbol);
  if (SIGNAL_TIMEFRAMES.includes(timeframe)) query.set("timeframe", timeframe);
  if (SIGNAL_STAGES.includes(stage)) query.set("stage", stage);
  if (actionable === true || actionable === false) query.set("actionable", String(actionable));
  const text = query.toString();
  return text ? `?${text}` : "";
}

export async function readSignals(fetcher = globalThis.fetch, filters = {}) {
  const page = await get(fetcher, signalsQuery(filters));
  if (!page || !Array.isArray(page.items)) throw new Error("The signals response is not in the expected form.");
  return page;
}

export async function readSignal(fetcher = globalThis.fetch, signalId) {
  if (!UUID.test(String(signalId ?? ""))) throw new Error("A signal id must be a canonical UUID.");
  const body = await get(fetcher, `/${signalId}`);
  if (!body?.signal || body.signal.signal_id !== signalId) throw new Error("The signal response does not match the requested id.");
  return body.signal;
}

// GET /api/signals/{id}/position (#733): the signal's SIMULATED position,
// strategy facts and tested expectations, computed on read. Read-only.
export async function readSignalPosition(fetcher = globalThis.fetch, signalId) {
  if (!UUID.test(String(signalId ?? ""))) throw new Error("A signal id must be a canonical UUID.");
  let body;
  try {
    body = await get(fetcher, `/${signalId}/position`);
  } catch (error) {
    // An API built before #733 has no such route: a bare 404 without a code,
    // or (Docker) its local gate refuses the unlisted path with 421.
    if ((error.status === 404 && !error.code) || (error.status === 421 && error.code === "LOCAL_HOST_REQUIRED")) {
      throw new Error(`This local API does not serve the signal position view yet (GET /api/signals/{id}/position; rebuild the API after #733). [${error.code ?? `HTTP ${error.status}`}]`);
    }
    throw error;
  }
  if (!body?.signal || body.signal.signal_id !== signalId || !body.position) throw new Error("The position response does not match the requested id.");
  return body;
}
