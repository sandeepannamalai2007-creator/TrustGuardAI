// ============================================================
// modules/phrase.js
// Typing signature: records attempts at a fixed phrase with exact
// key-down / key-up timestamps, enrolls them as the user's
// personal template, and powers behavioural step-up verification.
// ============================================================

import { apiPhraseStatus, apiPhraseEnroll, apiVerifyStepUpPhrase } from "./api.js";
import { logTelemetry, updateLiveStatus } from "./ui.js";

export const ENROLL_TARGET = 15;
let currentPhrase = "trustguard";   // updated from the backend status endpoint

/**
 * Attach a recorder to an <input>. Calls onAttempt(events) each time the phrase
 * is typed exactly, with no corrections. events = [{key, down, up}, ...] in ms
 * from performance.now(). Any wrong key or Backspace restarts the attempt.
 */
export function attachPhraseRecorder(input, getPhrase, { onAttempt, onReset }) {
    let events = [];
    const pending = new Map();   // event.code -> index in events

    const reset = (reason) => {
        events = [];
        pending.clear();
        input.value = "";
        if (reason && onReset) onReset(reason);
    };

    input.addEventListener("paste", (e) => { e.preventDefault(); reset("Paste is not allowed — please type the phrase."); });

    input.addEventListener("keydown", (e) => {
        if (e.repeat) { e.preventDefault(); return; }
        const phrase = getPhrase();
        if (e.key.length !== 1) {
            if (e.key === "Backspace") { e.preventDefault(); reset("Attempt restarted — type it in one go, without corrections."); }
            return;   // Shift, Tab, arrows etc. are ignored
        }
        if (phrase[events.length] !== e.key) {
            e.preventDefault();
            reset(`Expected "${phrase}" — attempt restarted.`);
            return;
        }
        pending.set(e.code, events.length);
        events.push({ key: e.key, down: performance.now(), up: null });
    });

    input.addEventListener("keyup", (e) => {
        const idx = pending.get(e.code);
        if (idx === undefined) return;
        pending.delete(e.code);
        events[idx].up = performance.now();

        const phrase = getPhrase();
        if (events.length === phrase.length && pending.size === 0) {
            const attempt = events.map(ev => ({ key: ev.key, down: ev.down, up: ev.up }));
            reset(null);
            onAttempt(attempt);
        }
    });

    input.addEventListener("blur", () => { if (events.length) reset(null); });
    return { reset };
}

// -----------------------------------------------------------------------
// Enrollment card
// -----------------------------------------------------------------------
export function initPhraseEnrollment(getSessionId, getAccessToken) {
    const card = document.getElementById("phraseCard");
    const input = document.getElementById("phraseInput");
    const phraseLabel = document.getElementById("phraseText");
    const progress = document.getElementById("phraseProgress");
    const bar = document.getElementById("phraseBar");
    const status = document.getElementById("phraseStatus");
    const reenrollBtn = document.getElementById("phraseReenrollBtn");
    if (!card || !input) return { refresh: () => {} };

    let phrase = "trustguard";
    let attempts = [];
    let enrolled = false;
    let replace = false;

    const render = (msg, tone = "muted") => {
        if (phraseLabel) phraseLabel.textContent = phrase;
        const n = enrolled && !replace ? ENROLL_TARGET : attempts.length;
        if (progress) progress.textContent = enrolled && !replace ? "ENROLLED" : `${n} / ${ENROLL_TARGET}`;
        if (bar) bar.style.width = `${Math.round(100 * n / ENROLL_TARGET)}%`;
        card.classList.toggle("phrase-enrolled", enrolled && !replace);
        input.disabled = !getSessionId() || (enrolled && !replace);
        input.placeholder = !getSessionId() ? "Start a session first" : (enrolled && !replace ? "Typing signature enrolled" : `Type: ${phrase}`);
        if (reenrollBtn) reenrollBtn.style.display = enrolled && !replace ? "inline-block" : "none";
        if (msg !== undefined && status) { status.textContent = msg; status.dataset.tone = tone; }
    };

    async function refresh() {
        attempts = []; replace = false;
        if (!getSessionId()) { enrolled = false; render(""); return; }
        try {
            const s = await apiPhraseStatus(getSessionId(), getAccessToken());
            phrase = s.phrase; currentPhrase = s.phrase; enrolled = s.enrolled;
            render(enrolled
                ? `Signature on file (${s.n_samples} samples). Used to verify you at step-up.`
                : `Type "${phrase}" ${ENROLL_TARGET} times at your natural pace to enroll.`);
        } catch (err) {
            render("Could not load typing-signature status.", "error");
        }
    }

    attachPhraseRecorder(input, () => phrase, {
        onReset: (reason) => render(reason, "warn"),
        onAttempt: async (attempt) => {
            attempts.push(attempt);
            render(`Attempt ${attempts.length} captured.`, "ok");
            if (attempts.length < ENROLL_TARGET) return;
            input.disabled = true;
            render("Building your personal template…");
            try {
                const res = await apiPhraseEnroll(getSessionId(), attempts, replace, getAccessToken());
                enrolled = true; replace = false; attempts = [];
                render(`Enrolled from ${res.n_samples} attempts. Step-up can now verify you by typing.`, "ok");
                logTelemetry(`[SIGNATURE] Typing signature enrolled (${res.n_samples} samples).`, "success");
                updateLiveStatus("Typing signature enrolled.");
            } catch (err) {
                attempts = [];
                render("Enrollment failed: " + err.message, "error");
            }
        },
    });

    if (reenrollBtn) reenrollBtn.addEventListener("click", () => {
        replace = true; attempts = [];
        render(`Re-enrolling: type "${phrase}" ${ENROLL_TARGET} times.`);
        input.focus();
    });

    render("");
    return { refresh };
}

// -----------------------------------------------------------------------
// Step-up by typing the phrase (2 consecutive attempts)
// -----------------------------------------------------------------------
export const STEP_UP_REPS = 2;

export function initPhraseStepUp(getSessionId, getAccessToken, onSuccess, onLocked = () => {}, onFlagged = () => {}) {
    const input = document.getElementById("stepUpPhraseInput");
    const msg = document.getElementById("stepUpErrorMsg");
    if (!input) return;

    let attempts = [];

    attachPhraseRecorder(input, () => currentPhrase, {
        onReset: (reason) => { if (msg) msg.textContent = reason; },
        onAttempt: async (attempt) => {
            attempts.push(attempt);
            if (attempts.length < STEP_UP_REPS) {
                if (msg) msg.textContent = `Attempt ${attempts.length}/${STEP_UP_REPS} captured — type "${currentPhrase}" once more to verify.`;
                return;
            }
            const submitted = attempts.splice(0, attempts.length);
            if (msg) msg.textContent = "Verifying typing signature…";
            try {
                const res = await apiVerifyStepUpPhrase(getSessionId(), submitted, getAccessToken());
                if (res.flagged_for_proctor || res.status === "flagged") {
                    input.disabled = true;
                    if (msg) msg.textContent = "⚠️ " + (res.message || "Session flagged for proctor review. Use your step-up PIN to clear now or continue while an invigilator reviews.");
                    logTelemetry("[STEP-UP FLAG] Typing signature failed — session flagged HIGH_RISK for proctor review.", "warning");
                    updateLiveStatus("Session flagged for proctor review. Enter PIN or continue.");
                    onFlagged(res);
                    return;
                }
                if (msg) msg.textContent = "";
                logTelemetry(`[STEP-UP AUTH] Verified by ${res.method}. Trust state restored.`, "success");
                updateLiveStatus("Step-Up verification successful. Normal security status restored.");
                onSuccess();
            } catch (err) {
                attempts = [];
                if (msg) msg.textContent = "❌ " + err.message;
                logTelemetry("Step-Up typing verification failed: " + err.message, "danger");
                if (err.status === 423) onLocked();   // too many wrong attempts
            }
        },
    });
}
