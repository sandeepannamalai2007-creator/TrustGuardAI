// ============================================================
// modules/secops.js
// Student-side security UI: the step-up re-authentication modal
// and the workstation lockout overlay. Proctor tools (lock/unlock,
// audit log, exports) live in the proctor console at /console.
// ============================================================

import { apiVerifyStepUp } from "./api.js";
import { logTelemetry, updateLiveStatus } from "./ui.js";

// -----------------------------------------------------------------------
// Step-Up Re-Authentication Modal
// -----------------------------------------------------------------------
export function showStepUpModal() {
    const modal = document.getElementById("stepUpModal");
    const phraseInput = document.getElementById("stepUpPhraseInput");
    const continueBtn = document.getElementById("continueFlaggedBtn");
    const errMsg = document.getElementById("stepUpErrorMsg");
    if (phraseInput) { phraseInput.disabled = false; phraseInput.value = ""; }
    if (continueBtn) continueBtn.style.display = "none";
    if (errMsg) errMsg.textContent = "";
    if (modal) {
        modal.style.display = "flex";
        logTelemetry("[STEP-UP AUTH] Re-authentication challenge presented to user.", "warning");
        updateLiveStatus("Security warning: Step-up re-authentication required.");
    }
}

export function hideStepUpModal() {
    const modal = document.getElementById("stepUpModal");
    const continueBtn = document.getElementById("continueFlaggedBtn");
    if (continueBtn) continueBtn.style.display = "none";
    if (modal) modal.style.display = "none";
}

export function initStepUpModal(getSessionId, getAccessToken, onLocked = () => {}, onSuccess = () => {}) {
    const verifyStepUpBtn = document.getElementById("verifyStepUpBtn");
    const stepUpPinInput = document.getElementById("stepUpPinInput");
    const stepUpErrorMsg = document.getElementById("stepUpErrorMsg");

    if (!verifyStepUpBtn) return;

    verifyStepUpBtn.addEventListener("click", async () => {
        const pin = stepUpPinInput ? stepUpPinInput.value.trim() : "";
        if (!pin) {
            if (stepUpErrorMsg) stepUpErrorMsg.textContent = "Please enter a PIN.";
            return;
        }
        try {
            await apiVerifyStepUp(getSessionId(), pin, getAccessToken ? getAccessToken() : null);
            hideStepUpModal();
            if (stepUpPinInput) stepUpPinInput.value = "";

            if (stepUpErrorMsg) stepUpErrorMsg.textContent = "";
            logTelemetry("[STEP-UP AUTH] Re-authentication successful! Trust state restored.", "success");
            updateLiveStatus("Step-Up verification successful. Normal security status restored.");
            onSuccess();
        } catch (error) {
            if (stepUpErrorMsg) stepUpErrorMsg.textContent = "❌ " + error.message;
            logTelemetry("Step-Up verification failed: " + error.message, "danger");
            if (error.status === 423) { hideStepUpModal(); onLocked(); }   // too many wrong attempts
        }
    });
}

// -----------------------------------------------------------------------
// Workstation lockout overlay
// -----------------------------------------------------------------------
export function lockWorkstation(uploadInterval, botInterval, resetSession, startSession) {
    console.warn("🔒 WORKSTATION LOCKED!");
    if (uploadInterval) clearInterval(uploadInterval);
    if (botInterval) clearInterval(botInterval);

    const typingArea = document.getElementById("typingArea");
    const simStopBtn = document.getElementById("simStopBtn");
    const simBotBtn = document.getElementById("simBotBtn");
    const simRandBtn = document.getElementById("simRandBtn");

    if (typingArea) { typingArea.value = ""; typingArea.disabled = true; typingArea.placeholder = "🔴 WORKSTATION LOCKED - Biometrics Policy Violated"; }
    // The account is locked server-side; clear the password so nothing is left filled in.
    const passwordInput = document.getElementById("passwordInput");
    if (passwordInput) passwordInput.value = "";
    if (simStopBtn) simStopBtn.disabled = true;
    if (simBotBtn) simBotBtn.disabled = true;
    if (simRandBtn) simRandBtn.disabled = true;

    let lockOverlay = document.getElementById("securityLockOverlay");
    if (!lockOverlay) {
        lockOverlay = document.createElement("div");
        lockOverlay.id = "securityLockOverlay";
        Object.assign(lockOverlay.style, {
            position: "fixed", top: "0", left: "0", width: "100vw", height: "100vh",
            backgroundColor: "rgba(8, 8, 12, 0.98)", backdropFilter: "blur(12px)",
            zIndex: "999999", display: "flex", flexDirection: "column",
            justifyContent: "center", alignItems: "center",
            color: "#ff0055", fontFamily: "'Outfit', sans-serif", textAlign: "center"
        });
        lockOverlay.innerHTML = `
            <div style="padding:50px;border:2px solid #ff0055;border-radius:16px;background:rgba(255,0,85,0.04);box-shadow:0 0 40px rgba(255,0,85,0.2);max-width:540px;animation:lockGlow 2s infinite alternate;">
                <svg width="80" height="80" viewBox="0 0 24 24" fill="none" stroke="#ff0055" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="margin-bottom:25px;filter:drop-shadow(0 0 8px rgba(255,0,85,0.6));"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect><path d="M7 11V7a5 5 0 0 1 10 0v4"></path></svg>
                <h1 style="color:#ff0055;margin-bottom:15px;font-size:2.2rem;font-weight:800;letter-spacing:2px;text-transform:uppercase;">🔒 WORKSTATION LOCKED</h1>
                <p style="color:#cbd5e1;margin-bottom:35px;line-height:1.6;font-size:1.1rem;max-width:440px;margin-left:auto;margin-right:auto;">Typing on this session stopped matching the enrolled student, or looked scripted. The account is now locked until an invigilator or administrator reviews it; signing in again will not work before then.</p>
                <button id="lockResetBtn" style="padding:14px 35px;font-size:1.05rem;font-weight:700;color:#ffffff;background:#ff0055;border:none;border-radius:8px;cursor:pointer;text-transform:uppercase;letter-spacing:1.5px;transition:all 0.3s;box-shadow:0 0 15px rgba(255,0,85,0.3);">Back to sign-in</button>
            </div>
            <style>@keyframes lockGlow{from{box-shadow:0 0 20px rgba(255,0,85,0.15);transform:scale(0.98);}to{box-shadow:0 0 45px rgba(255,0,85,0.35);transform:scale(1);}}</style>
        `;
        document.body.appendChild(lockOverlay);
        document.getElementById("lockResetBtn").addEventListener("click", () => {
            lockOverlay.remove();
            if (simStopBtn) simStopBtn.disabled = false;
            if (simBotBtn) simBotBtn.disabled = false;
            if (simRandBtn) simRandBtn.disabled = false;
            resetSession();
            // A new session needs the password again (it was cleared when the lock happened).
            const startBtn = document.getElementById("startBtn");
            const endBtn = document.getElementById("endBtn");
            if (startBtn) startBtn.disabled = false;
            if (endBtn) endBtn.disabled = true;
            document.getElementById("passwordInput")?.focus();
        });
    }
}
