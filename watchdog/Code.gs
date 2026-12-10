// TTGT Watchdog 1.0 — separate Apps Script project, no public web app.
const API = 'https://api.github.com/repos/kaspe81/ttgt-schedule-data/actions/workflows/update.yml';
const MINUTE = 60000;
const SLOTS = [307,427,547,667,697,727,757,787,817,847,877,907,937,967,997,1027,1087,1147];
const GRACE = 2 * MINUTE;
const RETRY = 5 * MINUTE;
const ALERT = 12 * MINUTE;
const WINDOW = 20 * MINUTE;
const MAX_ATTEMPTS = 2;

function dueSlot(now) {
  const d = new Date(now);
  const midnight = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  for (let i = SLOTS.length - 1; i >= 0; i--) {
    const slot = midnight + SLOTS[i] * MINUTE;
    if (now >= slot) return now - slot < WINDOW ? slot : null;
  }
  return null;
}

function relevantRun(run) {
  return run.event === 'schedule' ||
    (run.event === 'workflow_dispatch' && ['TTGT watchdog', 'TTGT live'].includes(run.display_title));
}

function planWatchdog(now, slot, state, runs) {
  if (slot === null || now - slot < GRACE || state.done) return 'idle';
  const recent = runs.filter(r => relevantRun(r) && Date.parse(r.created_at) >= slot);
  if (recent.some(r => r.status === 'completed' && r.conclusion === 'success')) return 'done';
  // All modes share the publication lock; never add a new queued run while any is active.
  if (runs.some(r => r.status !== 'completed')) return 'hold';
  if (state.attempts >= MAX_ATTEMPTS) return 'hold';
  if (state.lastAttempt && now - state.lastAttempt < RETRY) return 'hold';
  return 'dispatch';
}

function requestGitHub(path, method, body, token) {
  const opts = {
    method: method, muteHttpExceptions: true, followRedirects: false,
    headers: {
      Authorization: 'Bearer ' + token,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'Cache-Control': 'no-cache'
    }
  };
  if (body !== undefined) {
    opts.contentType = 'application/json';
    opts.payload = JSON.stringify(body);
  }
  let response;
  try { response = UrlFetchApp.fetch(API + path, opts); }
  catch (_) { throw new Error('GitHub network request failed'); }
  const code = response.getResponseCode();
  if (code < 200 || code >= 300) throw new Error('GitHub HTTP ' + code);
  const raw = response.getContentText();
  return raw ? JSON.parse(raw) : null;
}

function readRuns(token) {
  const result = requestGitHub('/runs?branch=main&per_page=30', 'get', undefined, token);
  if (!result || !Array.isArray(result.workflow_runs)) throw new Error('Unexpected runs response');
  return result.workflow_runs;
}

function alertOnce(props, state, slot, reason) {
  if (state.alerted) return;
  state.alerted = true;
  props.setProperty('WATCHDOG_STATE', JSON.stringify(state));
  const message = 'TTGT Watchdog: ' + new Date(slot).toISOString() + ' — ' + reason;
  console.warn(message);
  const email = props.getProperty('WATCHDOG_ALERT_EMAIL');
  if (email) {
    try { MailApp.sendEmail(email, 'TTGT Watchdog: задержка запуска', message); }
    catch (_) { console.warn('Watchdog email delivery failed'); }
  }
}

function watchdogTick() {
  const now = Date.now();
  const slot = dueSlot(now);
  if (slot === null || now - slot < GRACE) return;
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const props = PropertiesService.getScriptProperties();
    if (props.getProperty('WATCHDOG_ENABLED') !== 'true') return;
    let state = JSON.parse(props.getProperty('WATCHDOG_STATE') || '{}');
    if (state.slot !== slot) state = {slot: slot, attempts: 0, lastAttempt: 0, done: false, alerted: false};
    if (state.done) return;
    const token = props.getProperty('GITHUB_TOKEN');
    if (!token) throw new Error('GITHUB_TOKEN is not configured');
    try {
      const runs = readRuns(token);
      const decision = planWatchdog(now, slot, state, runs);
      if (decision === 'done') {
        state.done = true;
        props.setProperty('WATCHDOG_STATE', JSON.stringify(state));
        console.log('TTGT slot complete: ' + new Date(slot).toISOString());
        return;
      }
      if (decision === 'dispatch') {
        // Persist before POST: network failure may hide a successful dispatch.
        state.attempts++;
        state.lastAttempt = now;
        props.setProperty('WATCHDOG_STATE', JSON.stringify(state));
        requestGitHub('/dispatches', 'post', {ref: 'main', inputs: {mode: 'watchdog'}}, token);
        console.log('TTGT fallback requested: ' + new Date(slot).toISOString() + ', attempt ' + state.attempts);
      }
      if (now - slot >= ALERT) alertOnce(props, state, slot, 'No successful automatic run yet');
    } catch (e) {
      // Only our sanitized error message is logged, never headers, token or response body.
      console.warn('TTGT API check failed: ' + e.message);
      if (now - slot >= ALERT) alertOnce(props, state, slot, 'GitHub API unavailable or authorization failed');
    }
  } finally { lock.releaseLock(); }
}

function testWatchdogConnection() {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('Set GITHUB_TOKEN in Script properties first');
  const workflow = requestGitHub('', 'get', undefined, token);
  if (!workflow || workflow.state !== 'active') throw new Error('GitHub workflow is not active');
  const runs = readRuns(token);
  console.log('GitHub read access OK; recent runs: ' + runs.length + '. No dispatch sent.');
}

function installWatchdog() {
  testWatchdogConnection();
  // Run once from the owning account. Reinstall is idempotent for that owner.
  ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === 'watchdogTick')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('watchdogTick').timeBased().everyMinutes(1).create();
  PropertiesService.getScriptProperties().setProperty('WATCHDOG_ENABLED', 'true');
  console.log('TTGT Watchdog enabled');
}

function stopWatchdog() {
  PropertiesService.getScriptProperties().setProperty('WATCHDOG_ENABLED', 'false');
  ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === 'watchdogTick')
    .forEach(t => ScriptApp.deleteTrigger(t));
}
