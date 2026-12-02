// ============================================================
// modules/account.js
// Sign-in fields in the header and the "Create account" dialog.
// ============================================================

import { apiRegister } from "./api.js";
import { logTelemetry, updateLiveStatus } from "./ui.js";

export function getCredentials() {
    return {
        userId: (document.getElementById("userIdInput")?.value || "").trim(),
        password: document.getElementById("passwordInput")?.value || "",
    };
}

export function initAccountUI(onSignIn = () => {}) {
    // Pressing Enter in the header sign-in fields starts the session.
    const signInForm = document.getElementById("signInForm");
    signInForm?.addEventListener("submit", (event) => event.preventDefault());
    for (const id of ["userIdInput", "passwordInput"]) {
        document.getElementById(id)?.addEventListener("keydown", (event) => {
            if (event.key === "Enter") { event.preventDefault(); onSignIn(); }
        });
    }

    const modal = document.getElementById("registerModal");
    const form = document.getElementById("registerForm");
    const openBtn = document.getElementById("registerOpenBtn");
    const cancelBtn = document.getElementById("regCancelBtn");
    const msg = document.getElementById("regMsg");
    const fields = {
        userId: document.getElementById("regUserId"),
        password: document.getElementById("regPassword"),
        pin: document.getElementById("regPin"),
    };
    if (!modal || !form) return;

    const show = (text, tone = "error") => { if (msg) { msg.textContent = text; msg.dataset.tone = tone; } };
    const open = () => {
        form.reset(); show("");
        fields.userId.value = getCredentials().userId;
        modal.style.display = "flex";
        (fields.userId.value ? fields.password : fields.userId).focus();
    };
    const close = () => { modal.style.display = "none"; };

    openBtn?.addEventListener("click", open);
    cancelBtn?.addEventListener("click", close);
    modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && modal.style.display === "flex") close(); });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const userId = fields.userId.value.trim();
        const password = fields.password.value;
        const pin = fields.pin.value.trim();
        if (!/^[A-Za-z0-9._-]{2,50}$/.test(userId)) return show("User ID: 2–50 letters, digits, '.', '_' or '-'.");
        if (password.length < 8) return show("Password must be at least 8 characters.");
        if (!/^\d{4,8}$/.test(pin)) return show("PIN must be 4–8 digits.");

        try {
            await apiRegister(userId, password, pin);
            document.getElementById("userIdInput").value = userId;
            document.getElementById("passwordInput").value = password;
            close();
            logTelemetry(`[ACCOUNT] Account '${userId}' created. Press Start Session to sign in.`, "success");
            updateLiveStatus("Account created. Press Start Session to sign in.");
        } catch (err) {
            show(err.message);
        }
    });
}
