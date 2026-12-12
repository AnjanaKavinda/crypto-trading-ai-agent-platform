import { API_ORIGIN } from "./runtime-config.mjs";
import { noAuthority } from "./learning-results.mjs";
const API = API_ORIGIN + "/api/research/decision-journal";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const SHA = /^[0-9a-f]{64}$/;
function check(value) { if (!value) throw new Error("Invalid journal response. No durable declaration is confirmed."); }
function ref(r, contract, schema) {
  check(r && r.artifact_type === contract && r.version === schema && UUID.test(r.artifact_id) && SHA.test(r.content_sha256));
}
const ts = t => typeof t === "string" && /Z$/.test(t) && Number.isFinite(Date.parse(t));
function common(e, profile = "PERSONAL_SPOT_RESEARCH") {
  check(UUID.test(e.entry_id) && UUID.test(e.request_id) && SHA.test(e.content_sha256) && SHA.test(e.request_sha256));
  check(e.profile === profile && e.operating_mode === "RESEARCH" && e.origin === "LOCAL_USER_DECLARATION" && e.identity_assurance === "LOCAL_SESSION_UNAUTHENTICATED");
  check(["qualification_authorized", "approval_authorized", "execution_authorized", "trade_facts_verified"].every(k => e[k] === false));
  check(["ABSTAIN", "EXTERNAL_TRADE_INTENT"].includes(e.declared_action) && typeof e.note === "string" && e.note.length <= 2000);
  check([e.declared_at, e.recorded_at].every(ts) && Date.parse(e.declared_at) <= Date.parse(e.recorded_at));
  if (e.supersedes !== null) { ref(e.supersedes, "C-107", e.schema_version); check(typeof e.correction_reason === "string" && e.correction_reason.length > 0); }
  else check(e.correction_reason === null);
}
// C-107v2 (E2c2): a declaration against the exact persisted C-002 snapshot and its C-003 VALID quality report.
function validateSnapshotEntry(e) {
  common(e); ref(e.source, "C-002", "1"); ref(e.quality_report, "C-003", "1");
  const o = e.snapshot_observation;
  check(o && typeof o.instrument_id === "string" && o.instrument_id && typeof o.timeframe === "string" && o.timeframe && Number.isInteger(o.candle_count) && o.candle_count >= 2 && o.quality_status === "VALID");
  check([o.as_of, o.last_candle_open_time, o.fresh_until].every(ts) && Date.parse(o.as_of) <= Date.parse(e.recorded_at) && Date.parse(e.recorded_at) <= Date.parse(o.fresh_until));
  return e;
}
// C-107v3 (#673, #682): a declaration on the Futures research files that were on
// screen, with its direction (LONG / SHORT on a trade intent; none on ABSTAIN).
const FUTURES_DATASETS = ["klines", "premium", "funding", "mark"];
function validateFuturesEntry(e) {
  common(e, "PERSONAL_RESEARCH"); check(noAuthority(e));
  check(e.declared_action === "ABSTAIN" ? e.direction === null : ["LONG", "SHORT"].includes(e.direction));
  const o = e.futures_observation;
  check(o && o.market === "usdm" && o.quality_status === "VALID" && typeof o.symbol === "string" && o.symbol && typeof o.interval === "string" && o.interval
    && Number.isInteger(o.candle_count) && o.candle_count >= 2 && ["INCLUDED", "MARK_FILE_NOT_FETCHED"].includes(o.mark_status) && Array.isArray(o.files));
  check([o.window_first_open, o.window_last_close, o.fresh_until].every(ts) && Date.parse(o.window_first_open) < Date.parse(o.window_last_close)
    && Date.parse(o.window_last_close) <= Date.parse(e.recorded_at) && Date.parse(e.recorded_at) <= Date.parse(o.fresh_until));
  check(o.files.every(f => f && FUTURES_DATASETS.includes(f.dataset) && typeof f.interval === "string" && SHA.test(f.file_sha256) && Number.isInteger(f.rows) && f.rows >= 1 && [f.fetched_at, f.first_time, f.last_time].every(ts)));
  const names = o.files.map(f => f.dataset).sort();
  check(names.join() === ["klines", "premium", "funding", ...(o.mark_status === "INCLUDED" ? ["mark"] : [])].sort().join());
  return e;
}
export function validateEntry(e) {
  if (e && e.contract_id === "C-107" && e.schema_version === "2") return validateSnapshotEntry(e);
  if (e && e.contract_id === "C-107" && e.schema_version === "3") return validateFuturesEntry(e);
  check(e && e.contract_id === "C-107" && e.schema_version === "1" && UUID.test(e.entry_id) && UUID.test(e.request_id) && SHA.test(e.content_sha256) && SHA.test(e.request_sha256));
  check(e.profile === "PERSONAL_SPOT_RESEARCH" && e.operating_mode === "RESEARCH" && e.origin === "LOCAL_USER_DECLARATION" && e.identity_assurance === "LOCAL_SESSION_UNAUTHENTICATED");
  check(["qualification_authorized", "approval_authorized", "execution_authorized", "trade_facts_verified"].every(k => e[k] === false));
  check(["ABSTAIN", "EXTERNAL_TRADE_INTENT"].includes(e.declared_action) && typeof e.note === "string" && e.note.length <= 2000);
  check(Object.hasOwn({"C-026":"2", "C-023":"1", "C-070":"2"}, e.source?.artifact_type));
  ref(e.source, e.source?.artifact_type, ({"C-026":"2", "C-023":"1", "C-070":"2"})[e.source?.artifact_type]);
  ref(e.market_context, "C-006", "5");
  check([e.declared_at, e.recorded_at].every(t => typeof t === "string" && /Z$/.test(t) && Number.isFinite(Date.parse(t))) && Date.parse(e.declared_at) <= Date.parse(e.recorded_at));
  check(e.source_observation && (e.source_observation.projection_state === null || typeof e.source_observation.projection_state === "string") && Array.isArray(e.source_observation.reasons));
  if (e.supersedes !== null) { ref(e.supersedes, "C-107", "1"); check(typeof e.correction_reason === "string" && e.correction_reason.length > 0); }
  else check(e.correction_reason === null);
  return e;
}
// Only a CURRENT, quality-VALID snapshot can be declared against (the server re-verifies and fails closed).
export function snapshotDecisionEligibility(snapshot) {
  if (!snapshot) return {ok:false, reason:"No snapshot is loaded. Load a chart first."};
  if (snapshot.temporal_context !== "CURRENT") return {ok:false, reason:"Historical cutoff reads cannot be declared against. Clear the cutoff to record a decision on the current snapshot."};
  if (snapshot.data_quality?.status !== "VALID") return {ok:false, reason:"Snapshot quality is " + (snapshot.data_quality?.status ?? "UNAVAILABLE") + ", not VALID. Refresh before recording a decision."};
  return {ok:true, target:{instrument_id:snapshot.instrument_id, timeframe:snapshot.timeframe, snapshot_id:snapshot.snapshot_id, quality_report_id:snapshot.data_quality.report_id}};
}
export async function journalRequest(fetcher, path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetcher(API + path, { method: body ? "POST" : "GET", credentials: "omit", cache: "no-store", signal: controller.signal,
      headers: body ? {"Content-Type":"application/json", Accept:"application/json"} : {Accept:"application/json"}, ...(body ? {body:JSON.stringify(body)} : {}) });
    if (!response.ok) {
      const failure = new Error(response.status === 409 ? "This request key already belongs to different content. Recover the original entry; do not retry with a new key." : "Journal request rejected or unconfirmed. Keep the request key and retry the identical declaration after recovery.");
      // The API's own problem (code, title, detail), when it served one; used to show its reason.
      try {
        const problem = await response.json();
        if (typeof problem?.code === "string" && /^[A-Z][A-Z0-9_]{2,63}$/.test(problem.code)) failure.code = problem.code;
        if (typeof problem?.title === "string") failure.title = problem.title.slice(0, 160);
        if (typeof problem?.detail === "string") failure.detail = problem.detail.slice(0, 400);
      } catch { /* an unreadable problem keeps the generic message */ }
      failure.rejected = true;
      throw failure;
    }
    return await response.json();
  } catch (error) {
    if (error.name === "AbortError" || error instanceof TypeError) throw new Error("Journal save/read is unconfirmed. Keep the same request key and retry; a new key could create a duplicate.");
    throw error;
  } finally { clearTimeout(timer); }
}
function el(document, tag, text) { const n = document.createElement(tag); if (text !== undefined) n.textContent = String(text); return n; }
function apiRef(r) { return {contract_id:r.artifact_type, artifact_id:r.artifact_id, schema_version:r.version, content_sha256:r.content_sha256}; }
// A snapshot target is {instrument_id, timeframe, snapshot_id, quality_report_id} of the chart on screen (C-107v2);
// otherwise `source` is a strategy-record reference (C-107v1). The server resolves and verifies both.
export function snapshotTarget(entry) {
  return {instrument_id:entry.snapshot_observation.instrument_id, timeframe:entry.snapshot_observation.timeframe, snapshot_id:entry.source.artifact_id, quality_report_id:entry.quality_report.artifact_id};
}
function sameRef(a, b) { return (a?.artifact_id ?? null) === (b?.artifact_id ?? null) && (a?.content_sha256 ?? null) === (b?.content_sha256 ?? null); }
function matches(entry, request, source, snapshot) {
  const common = entry.request_id === request.request_id && entry.declared_action === request.declared_action && entry.note === request.note && Date.parse(entry.declared_at) === Date.parse(request.declared_at) && entry.correction_reason === request.correction_reason && sameRef(entry.supersedes, request.supersedes);
  if (snapshot) return common && entry.schema_version === "2" && entry.source.artifact_id === snapshot.snapshot_id && entry.quality_report.artifact_id === snapshot.quality_report_id && entry.snapshot_observation.instrument_id === snapshot.instrument_id && entry.snapshot_observation.timeframe === snapshot.timeframe;
  return common && entry.schema_version === "1" && entry.source.artifact_id === source.artifact_id && entry.source.content_sha256 === source.content_sha256 && entry.source.artifact_type === source.contract_id && entry.source.version === source.schema_version;
}
// Quick choice (prototype "Abstain | Trade intent"): two pressed-state buttons
// that behave like the select of the full form. The declaration time is the
// moment of the first save, so it is always prospective.
function choiceButtons(document, form) {
  const state = { value: "", disabled: false };
  const group = el(document, "div"); group.className = "segmented decision-choice";
  group.setAttribute("role", "group"); group.setAttribute("aria-label", "Declared action");
  const buttons = [["ABSTAIN", "Abstain", "I am not trading this coin now (NO_TRADE)."], ["EXTERNAL_TRADE_INTENT", "Trade intent", "I intend to place this trade myself, outside the platform (no platform authority)."]].map(([v, t, hint]) => {
    const b = el(document, "button", t); b.type = "button"; b.dataset.action = v; b.title = hint; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => { if (state.disabled) return; state.value = v; buttons.forEach(x => x.setAttribute("aria-pressed", String(x === b))); });
    return b;
  });
  group.append(...buttons); form.append(group);
  return { get value() { return state.value; }, set disabled(d) { state.disabled = d; buttons.forEach(b => { b.disabled = d; }); } };
}
export function renderJournalForm(document, parent, source, {fetcher = globalThis.fetch, previous = null, saved = () => {}, uuid = () => globalThis.crypto.randomUUID(), snapshot = null, quick = false, subject = null} = {}) {
  const form = el(document, "form");
  const compact = quick && !previous;
  function label(text, input) { const n = el(document, "label", text); n.append(input); form.append(n); }
  let action; let date;
  const note = el(document, "textarea"); note.maxLength = 2000;
  const reason = previous ? el(document, "textarea") : null;
  if (reason) { reason.required = true; reason.maxLength = 2000; }
  if (compact) {
    form.className = "quick-decision";
    form.append(el(document, "p", "Saved with a timestamp against " + (subject ?? "this coin") + "'s exact snapshot. Builds your prospective track record. Unverified local declaration — no trade authority. Do not enter credentials."));
    action = choiceButtons(document, form);
    date = { value: "", disabled: false };
    note.placeholder = "What I see, what would change my mind";
    label("Note (why)", note);
  } else {
    const title = el(document, "h3", previous ? "Append a correction" : snapshot ? "Record my decision on this snapshot" : "Record your research declaration");
    action = el(document, "select"); action.required = true;
    for (const [v,t] of [["", "Choose your declared action"], ["ABSTAIN", "Abstain"], ["EXTERNAL_TRADE_INTENT", "External trade intention (no platform authority)"]]) { const n = el(document, "option", t); n.value = v; action.append(n); }
    date = el(document, "input"); date.type = "text"; date.value = new Date().toISOString(); date.required = true;
    form.append(title, el(document, "p", "Unverified local user declaration. Backend outcome remains separate. External intention is not a recommendation, approval or execution instruction. Backdating does not establish prospective recording. Do not enter credentials."));
    label("Declared action", action); label("Declared at (UTC ISO timestamp)", date); label("Plain-text note (optional)", note);
    if (reason) label("Correction reason", reason);
  }
  const status = el(document, "p"); status.setAttribute("role", "status");
  const key = el(document, "p"); const submit = el(document, "button", "Save declaration"); submit.type = "submit";
  if (compact) { submit.className = "primary"; key.className = "card-note"; }
  form.append(key, submit, status); parent.append(form);
  let request = null; let busy = false;
  form.addEventListener("submit", async event => {
    event.preventDefault(); if (busy) return;
    if (!request) {
      if (compact) {
        if (!action.value) { status.textContent = "Choose Abstain or Trade intent first."; return; }
        date.value = new Date().toISOString();
      }
      if (!["ABSTAIN", "EXTERNAL_TRADE_INTENT"].includes(action.value) || !Number.isFinite(Date.parse(date.value)) || !/(?:Z|[+-]\d\d:\d\d)$/.test(date.value) || (reason && !reason.value.trim())) { status.textContent = "Choose an action and supply a valid timezone-aware declaration time and correction reason where applicable."; return; }
      const supersedes = previous ? apiRef({artifact_type:"C-107", artifact_id:previous.entry_id, version:previous.schema_version, content_sha256:previous.content_sha256}) : null;
      request = {request_id:uuid(), ...(snapshot ? {instrument_id:snapshot.instrument_id, timeframe:snapshot.timeframe, snapshot_id:snapshot.snapshot_id, quality_report_id:snapshot.quality_report_id} : {source}), declared_action:action.value, declared_at:new Date(date.value).toISOString(), note:note.value, supersedes, correction_reason:reason ? reason.value : null};
      [action, date, note, ...(reason ? [reason] : [])].forEach(n => n.disabled = true);
      key.textContent = "Request key (retain for recovery): " + request.request_id;
    }
    busy = true; submit.disabled = true; status.textContent = "Saving and verifying durable readback…";
    try {
      const entry = validateEntry(await journalRequest(fetcher, "", request));
      check(matches(entry, request, source, snapshot));
      submit.hidden = true;
      status.textContent = "Saved unverified research declaration " + entry.entry_id + " at " + entry.recorded_at + ". No trade authority granted.";
      saved(entry);
    } catch (error) { status.textContent = (snapshot && /rejected/.test(error.message) ? "The API rejected this snapshot declaration (the snapshot may no longer be the latest VALID one, or it went stale). Reload the chart, then record against the snapshot now on screen. " : "") + error.message + served(error); submit.textContent = "Retry identical declaration"; submit.disabled = false; }
    finally { busy = false; }
  });
  return form;
}
// The API's own reason for a rejection, as served ("" when it served none).
const served = error => error?.code ? " API: " + [error.title, error.detail].filter(Boolean).join(" — ") + " [" + error.code + "]" : "";
const utcText = t => String(t).slice(0, 16).replace("T", " ");

// ---------- C-107v3: Futures decisions (#673) ----------
// The served Futures research view (GET /api/research/futures/{symbol}) the chart
// draws. A decision records exactly its files (viewed_files: dataset -> file_sha256),
// symbol, interval and window size; the server re-validates them and refuses when a
// file changed (JOURNAL_FUTURES_DATA_CHANGED) or the data is too old (…_DATA_STALE).
export function futuresDecisionTarget(body, asOf) {
  const p = Array.isArray(body?.provenance) ? body.provenance : [];
  const names = p.map(item => item?.dataset);
  const ok = body && body.market === "usdm" && typeof body.symbol === "string" && body.symbol && typeof body.interval === "string" && body.interval
    && body.window && ts(String(body.window.end).replace(/\+00:00$/, "Z")) && Number.isInteger(body.window.limit) && body.window.limit >= 2 && body.window.limit <= 1000
    && noAuthority(body.authority) && p.length && new Set(names).size === names.length
    && ["klines", "premium", "funding"].every(name => names.includes(name)) && names.every(name => FUTURES_DATASETS.includes(name))
    && p.every(item => SHA.test(item.file_sha256) && typeof item.fetched_at === "string" && Number.isFinite(Date.parse(item.fetched_at)))
    && typeof asOf === "string" && Number.isFinite(Date.parse(asOf));
  if (!ok) return {ok:false, reason:"Record my decision — the Futures research data on screen does not serve everything a decision records (each file's digest and the window), so no decision can be recorded on it."};
  return {ok:true, target:{symbol:body.symbol, interval:body.interval, limit:body.window.limit, lastClose:body.window.end, fetchedAt:asOf,
    viewedFiles:Object.fromEntries(p.map(item => [item.dataset, item.file_sha256])), files:p.map(item => ({dataset:item.dataset, fetched_at:item.fetched_at}))}};
}
export const futuresRecordsText = target => "Your decision records the research data up to " + utcText(target.lastClose) + " UTC (fetched " + utcText(target.fetchedAt) + "). Live candles after it are shown for context only and are not recorded.";
// Codes after which the data on screen must be read again before any decision.
export const FUTURES_READ_AGAIN = Object.freeze(["JOURNAL_FUTURES_DATA_STALE", "JOURNAL_FUTURES_DATA_CHANGED"]);
function futuresMatches(entry, request) {
  const o = entry.futures_observation;
  const files = Object.fromEntries(o.files.map(item => [item.dataset, item.file_sha256]));
  const viewed = Object.entries(request.viewed_files);
  return entry.schema_version === "3" && entry.request_id === request.request_id && entry.declared_action === request.declared_action && entry.direction === request.direction
    && entry.note === request.note && Date.parse(entry.declared_at) === Date.parse(request.declared_at) && o.symbol === request.symbol && o.interval === request.interval
    && Object.keys(files).length === viewed.length && viewed.every(([name, sha]) => files[name] === sha);
}
export function renderFuturesForm(document, parent, target, {fetcher = globalThis.fetch, uuid = () => globalThis.crypto.randomUUID(), saved = () => {}, readAgain = () => {}} = {}) {
  const form = el(document, "form"); form.className = "quick-decision futures-decision";
  form.append(el(document, "p", "Saved with a timestamp against the Futures research data on screen (" + target.symbol + " perpetual · " + target.interval + "). Builds your prospective track record. Unverified local declaration — no trade authority. Do not enter credentials."));
  const records = el(document, "p", futuresRecordsText(target)); records.className = "futures-records";
  // The served data age: the last closed candle and each file's fetch time, exactly as served.
  const age = el(document, "p", "Research data age (as served): last close " + utcText(target.lastClose) + " UTC · " + target.files.map(item => item.dataset + " fetched " + utcText(item.fetched_at) + " UTC").join(" · ") + ". The API refuses a decision on data that is too old or that changed since it was read.");
  age.className = "card-note futures-age";
  form.append(records, age);
  const action = choiceButtons(document, form);
  // Direction: only for a trade intent (LONG or SHORT on Futures).
  const direction = { value: "" };
  const sides = el(document, "div"); sides.className = "segmented decision-direction"; sides.hidden = true;
  sides.setAttribute("role", "group"); sides.setAttribute("aria-label", "Direction");
  const sideButtons = ["LONG", "SHORT"].map(value => {
    const b = el(document, "button", value === "LONG" ? "Long" : "Short"); b.type = "button"; b.dataset.direction = value; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => { if (b.disabled) return; direction.value = value; sideButtons.forEach(x => x.setAttribute("aria-pressed", String(x === b))); });
    return b;
  });
  sides.append(...sideButtons); form.append(sides);
  form.querySelector(".decision-choice").addEventListener("click", () => { sides.hidden = action.value !== "EXTERNAL_TRADE_INTENT"; if (sides.hidden) { direction.value = ""; sideButtons.forEach(x => x.setAttribute("aria-pressed", "false")); } });
  const note = el(document, "textarea"); note.maxLength = 2000; note.placeholder = "What I see, what would change my mind";
  const noteLabel = el(document, "label", "Note (why)"); noteLabel.append(note); form.append(noteLabel);
  const status = el(document, "p"); status.setAttribute("role", "status");
  const key = el(document, "p"); key.className = "card-note";
  const submit = el(document, "button", "Save declaration"); submit.type = "submit"; submit.className = "primary";
  const again = el(document, "button", "Read again"); again.type = "button"; again.hidden = true; again.className = "ghost-button";
  again.addEventListener("click", () => readAgain());
  form.append(key, submit, again, status); parent.append(form);
  let request = null; let busy = false;
  form.addEventListener("submit", async event => {
    event.preventDefault(); if (busy) return;
    if (!request) {
      if (!action.value) { status.textContent = "Choose Abstain or Trade intent first."; return; }
      if (action.value === "EXTERNAL_TRADE_INTENT" && !direction.value) { status.textContent = "Choose Long or Short for a trade intent."; return; }
      request = {request_id:uuid(), market:"usdm", symbol:target.symbol, interval:target.interval, limit:target.limit, viewed_files:{...target.viewedFiles},
        declared_action:action.value, direction:action.value === "ABSTAIN" ? null : direction.value, declared_at:new Date().toISOString(), note:note.value, supersedes:null, correction_reason:null};
      action.disabled = true; sideButtons.forEach(b => { b.disabled = true; }); note.disabled = true;
      key.textContent = "Request key (retain for recovery): " + request.request_id;
    }
    busy = true; submit.disabled = true; status.textContent = "Saving and verifying durable readback…";
    try {
      const entry = validateEntry(await journalRequest(fetcher, "", request));
      check(futuresMatches(entry, request));
      submit.hidden = true;
      status.textContent = "Saved unverified research declaration " + entry.entry_id + " at " + entry.recorded_at + ". No trade authority granted.";
      saved(entry);
    } catch (error) {
      if (FUTURES_READ_AGAIN.includes(error.code)) {
        // Nothing was saved: the data on screen is too old or changed. Read it again before deciding.
        status.textContent = "Not saved." + served(error);
        submit.hidden = true; again.hidden = false;
      } else {
        // Rejected: the API's reason. Anything else (no reply, an unreadable or non-matching reply): not confirmed.
        status.textContent = error.rejected ? "Not saved. " + error.message + served(error) : "Not confirmed: " + error.message;
        submit.textContent = "Retry identical declaration"; submit.disabled = false;
      }
    } finally { busy = false; }
  });
  return form;
}
export function renderEntry(document, parent, entry) {
  validateEntry(entry);
  const card = el(document, "section"); card.className = "panel";
  const o = entry.snapshot_observation;
  const f = entry.futures_observation;
  const context = entry.schema_version === "3"
    ? [["Market", "Futures (USD-M) · " + f.symbol + " perpetual · " + f.interval + " · " + f.candle_count + " candles"], ["Direction", entry.direction ?? "None (ABSTAIN)"],
      ["Research data", f.window_first_open + " → last close " + f.window_last_close], ["Files", f.files.map(item => item.dataset + " " + item.file_sha256 + " (fetched " + item.fetched_at + ")").join(" · ")],
      ["Mark price", f.mark_status], ["Fresh until", f.fresh_until]]
    : entry.schema_version === "2"
    ? [["Snapshot", entry.source.artifact_id + " / " + entry.source.content_sha256], ["Quality report", entry.quality_report.artifact_id + " · " + o.quality_status], ["Market", o.instrument_id + " · " + o.timeframe + " · " + o.candle_count + " candles"], ["Snapshot as of", o.as_of], ["Last candle open", o.last_candle_open_time], ["Fresh until", o.fresh_until]]
    : [["Source", entry.source.artifact_type + " / " + entry.source.artifact_id + " / " + entry.source.content_sha256], ["Recorded backend projection", entry.source_observation.projection_state ?? "Unavailable"], ["Recorded backend reasons", entry.source_observation.reasons.join(" · ")]];
  for (const [label, value] of [["User declaration", entry.declared_action], ["Entry", entry.entry_id], ["Request key", entry.request_id], ["SHA-256", entry.content_sha256], ...context, ["Declared at", entry.declared_at], ["Recorded at", entry.recorded_at], ["Note", entry.note], ["Supersedes", entry.supersedes?.artifact_id ?? "None"], ["Correction reason", entry.correction_reason ?? "None"]]) card.append(el(document, "p", label + ": " + value));
  card.append(el(document, "p", "LOCAL_SESSION_UNAUTHENTICATED · trade facts unverified · no qualification, approval or execution authority. Corrections are not independent performance samples."));
  parent.append(card); return card;
}
export function mountJournal(document, parent, source, fetcher = globalThis.fetch, {snapshot = null, futures = null, readAgain = () => {}, quick = false, subject = null, history: withHistory = true, saved = () => {}} = {}) {
  const section = el(document, "section"); section.className = quick ? "journal-quick" : "panel";
  parent.append(section);
  const savedBox = el(document, "div");
  const onSaved = entry => { savedBox.replaceChildren(); renderEntry(document, savedBox, entry); saved(entry); };
  if (futures) renderFuturesForm(document, section, futures, {fetcher, readAgain, saved: onSaved});
  else renderJournalForm(document, section, source, {fetcher, snapshot, quick, subject, saved: onSaved});
  section.append(savedBox);
  if (!withHistory) return section;
  const history = el(document, "div"); const status = el(document, "p"); status.setAttribute("role", "status");
  const refresh = el(document, "button", "Read declaration history"); refresh.type = "button";
  const next = el(document, "button", "Next declarations"); next.type = "button"; next.disabled = true;
  const heading = el(document, "h3", "Research declaration history"); if (quick) heading.className = "subhead";
  section.append(heading, refresh, next, status, history);
  let cursor = null;
  async function load(after) {
    refresh.disabled = true; next.disabled = true; history.replaceChildren();
    try {
      const page = await journalRequest(fetcher, "?limit=20" + (after ? "&cursor=" + encodeURIComponent(after) : ""));
      check(page && Array.isArray(page.items) && page.items.length <= 20 && (page.next_cursor === null || UUID.test(page.next_cursor)));
      page.items.forEach(validateEntry);
      for (const entry of page.items) {
        const card = renderEntry(document, history, entry);
        // A Futures correction needs the research files on screen; it is not offered from the history.
        if (entry.schema_version === "3") { card.append(el(document, "p", "Corrections of a Futures decision are not available from the history.")); continue; }
        const correct = el(document, "button", "Append correction"); correct.type = "button"; card.append(correct);
        correct.addEventListener("click", () => { correct.disabled = true; renderJournalForm(document, card, entry.schema_version === "2" ? null : apiRef(entry.source), {fetcher, previous:entry, snapshot:entry.schema_version === "2" ? snapshotTarget(entry) : null}); });
      }
      cursor = page.next_cursor; next.disabled = cursor === null; status.textContent = page.items.length ? "Stored declarations. Originals and corrections remain visible." : "No saved declarations.";
    } catch(error) { cursor = null; status.textContent = error.message; }
    finally { refresh.disabled = false; }
  }
  refresh.addEventListener("click", () => { void load(null); }); next.addEventListener("click", () => { if (cursor) void load(cursor); });
  return section;
}
