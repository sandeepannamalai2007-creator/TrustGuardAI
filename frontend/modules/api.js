// ============================================================
// modules/api.js
// Handles all backend communication: fetch wrapper, session
// lifecycle (start), step-up verification, admin login, and admin actions.
// ============================================================

/**
 * Where the API lives:
 *  - window.TRUSTGUARD_API_URL, if a deployment sets it (e.g. a static host in front of a separate API);
 *  - the local API (127.0.0.1:8000) when the page is opened from a dev server or a file;
 *  - otherwise the same origin, because the API serves this dashboard itself at /app/.
 */
function resolveApiUrl() {
    if (typeof window === "undefined") return "http://127.0.0.1:8000";   // Node (unit tests)
    if (window.TRUSTGUARD_API_URL) return window.TRUSTGUARD_API_URL.replace(/\/$/, "");
    const { protocol, port, origin } = window.location;
    if (protocol === "file:" || ["5500", "5501"].includes(port)) return "http://127.0.0.1:8000";
    return origin;
}

export const API_URL = resolveApiUrl();

let adminAccessToken = null;

/**
 * fetch() with an AbortController timeout.
 */
export async function fetchWithTimeout(url, options = {}, timeoutMs = 10000) {
    const controller = new AbortController();
    const id = setTimeout(() => controller.abort(), timeoutMs);
    try {
        const response = await fetch(url, { ...options, signal: controller.signal });
        clearTimeout(id);
        return response;
    } catch (error) {
        clearTimeout(id);
        throw error;
    }
}

/**
 * POST /session/start — creates a new backend session and returns
 * { session_id, access_token }.
 */
export async function apiStartSession(userId, password) {
    const response = await fetchWithTimeout(API_URL + "/session/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, password, demo_mode: true })
    }, 10000);
    return jsonOrThrow(response, "Sign-in failed");
}

/** POST /auth/register — create an account (password + personal step-up PIN). */
export async function apiRegister(userId, password, stepUpPin) {
    const response = await fetchWithTimeout(API_URL + "/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, password, step_up_pin: stepUpPin })
    }, 10000);
    return jsonOrThrow(response, "Registration failed");
}

/**
 * POST /session/features — submits a biometric feature vector.
 * Requires a valid Bearer token matching session_id and user_id.
 */
/** POST /session/end — sign out of a monitored session. */
export async function apiEndSession(sessionId, accessToken) {
    const response = await fetchWithTimeout(`${API_URL}/session/end`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Authorization": `Bearer ${accessToken}` },
        body: JSON.stringify({ session_id: sessionId })
    }, 10000);
    return jsonOrThrow(response, "Sign-out failed");
}

export async function apiSendFeatures(featureVector, accessToken) {
    const headers = { "Content-Type": "application/json" };
    if (accessToken) {
        headers["Authorization"] = `Bearer ${accessToken}`;
    }

    const response = await fetchWithTimeout(`${API_URL}/session/features`, {
        method: "POST",
        headers,
        body: JSON.stringify(featureVector)
    }, 10000);

    if (!response.ok) {
        throw new Error("Server responded with " + response.status);
    }
    return response.json();
}

/**
 * POST /session/step-up/verify — submits user re-auth PIN.
 * Requires Bearer JWT matching session_id and user_id.
 */
export async function apiVerifyStepUp(sessionId, pin, accessToken) {
    const headers = { "Content-Type": "application/json" };
    if (accessToken) {
        headers["Authorization"] = `Bearer ${accessToken}`;
    }

    const response = await fetchWithTimeout(`${API_URL}/session/step-up/verify`, {
        method: "POST",
        headers,
        body: JSON.stringify({ session_id: sessionId, pin })
    }, 10000);
    return jsonOrThrow(response, "Verification failed");
}

/**
 * Helper to obtain or reuse Admin JWT token
 */
export async function getAdminToken(adminPin) {
    if (adminAccessToken) return adminAccessToken;
    const response = await fetchWithTimeout(`${API_URL}/admin/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ admin_pin: adminPin })
    }, 10000);
    if (!response.ok) {
        throw new Error("Admin authentication failed (invalid PIN)");
    }
    const data = await response.json();
    adminAccessToken = data.access_token;
    return adminAccessToken;
}

/**
 * POST /session/override/lock — admin force-lock.
 * Requires Admin JWT + Admin PIN.
 */
export async function apiOverrideLock(sessionId, adminPin) {
    const token = await getAdminToken(adminPin);
    return fetchWithTimeout(`${API_URL}/session/override/lock`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "Authorization": `Bearer ${token}`
        },
        body: JSON.stringify({ session_id: sessionId, admin_pin: adminPin })
    }, 10000);
}

/**
 * POST /session/override/unlock — admin emergency unlock.
 * Requires Admin JWT + Admin PIN.
 */
export async function apiOverrideUnlock(sessionId, adminPin) {
    const token = await getAdminToken(adminPin);
    return fetchWithTimeout(`${API_URL}/session/override/unlock`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "Authorization": `Bearer ${token}`
        },
        body: JSON.stringify({ session_id: sessionId, admin_pin: adminPin })
    }, 10000);
}

/**
 * GET /session/history — admin audit ledger.
 * Requires Admin JWT + Admin PIN header.
 */
export async function apiFetchAuditLogs(pin) {
    const token = await getAdminToken(pin);
    const response = await fetchWithTimeout(`${API_URL}/session/history`, {
        method: "GET",
        headers: {
            "X-Admin-PIN": pin,
            "Authorization": `Bearer ${token}`
        }
    }, 10000);
    if (response.status === 403) throw new Error("Invalid Security PIN or Admin Role");
    if (!response.ok) throw new Error("Server error: " + response.status);
    return response.json();
}

/**
 * GET /session/export/csv — download audit CSV.
 * Requires Admin JWT + Admin PIN header.
 */
export async function apiExportCsv(pin) {
    const token = await getAdminToken(pin);
    const response = await fetchWithTimeout(`${API_URL}/session/export/csv`, {
        method: "GET",
        headers: {
            "X-Admin-PIN": pin,
            "Authorization": `Bearer ${token}`
        }
    }, 10000);
    if (!response.ok) throw new Error("HTTP error " + response.status);
    return response.text();
}

function authHeaders(accessToken) {
    const headers = { "Content-Type": "application/json" };
    if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;
    return headers;
}

/** Throws an Error carrying the server's message and HTTP status (error.status). */
async function jsonOrThrow(response, fallback) {
    if (!response.ok) {
        let detail = fallback;
        try {
            const err = await response.json();
            if (typeof err.detail === "string") detail = err.detail;
            else if (Array.isArray(err.detail) && err.detail[0]?.msg) detail = err.detail[0].msg;   // 422 validation
        } catch { /* non-JSON error */ }
        const error = new Error(detail);
        error.status = response.status;
        throw error;
    }
    return response.json();
}

/** GET /biometrics/phrase/status — is a typing signature enrolled for this user? */
export async function apiPhraseStatus(sessionId, accessToken) {
    const response = await fetchWithTimeout(
        `${API_URL}/biometrics/phrase/status?session_id=${encodeURIComponent(sessionId)}`,
        { headers: authHeaders(accessToken) }, 10000);
    return jsonOrThrow(response, "Status request failed");
}

/** POST /biometrics/phrase/enroll — build the personal phrase template. */
export async function apiPhraseEnroll(sessionId, attempts, replace, accessToken) {
    const response = await fetchWithTimeout(`${API_URL}/biometrics/phrase/enroll`, {
        method: "POST",
        headers: authHeaders(accessToken),
        body: JSON.stringify({ session_id: sessionId, attempts, replace }),
    }, 15000);
    return jsonOrThrow(response, "Enrollment failed");
}

/** POST /session/step-up/verify with a typed phrase attempt instead of a PIN. */
export async function apiVerifyStepUpPhrase(sessionId, attempt, accessToken) {
    const response = await fetchWithTimeout(`${API_URL}/session/step-up/verify`, {
        method: "POST",
        headers: authHeaders(accessToken),
        body: JSON.stringify({ session_id: sessionId, phrase_attempt: attempt }),
    }, 10000);
    return jsonOrThrow(response, "Verification failed");
}
