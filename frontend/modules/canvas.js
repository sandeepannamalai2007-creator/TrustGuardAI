// ============================================================
// modules/canvas.js
// Three canvas renderers:
//  - drawBgRain()      Ambient cyber rain background
//  - drawKinematics()  Live mouse kinematics overlay
//  - drawSecOpsChart() SecOps real-time trust trend chart
// ============================================================

// -----------------------------------------------------------------------
// 1. Background cyber rain
// -----------------------------------------------------------------------
const bgCanvas = document.getElementById("bgCanvas");
const bgCtx = bgCanvas ? bgCanvas.getContext("2d") : null;
const BG_FONT_SIZE = 14;
let bgColumns = [];

function resizeBgCanvas() {
    if (!bgCanvas) return;
    bgCanvas.width = window.innerWidth;
    bgCanvas.height = window.innerHeight;
    const numColumns = Math.floor(bgCanvas.width / 26);
    bgColumns = [];
    for (let i = 0; i < numColumns; i++) {
        bgColumns.push({
            x: i * 26,
            y: Math.random() * -bgCanvas.height,
            speed: 1.5 + Math.random() * 2.0,
            chars: Array.from({ length: 15 }, () => Math.random() > 0.5 ? "1" : "0")
        });
    }
}

function drawBgRain() {
    if (!bgCanvas || !bgCtx) return;
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    bgCtx.fillStyle = isLight ? "rgba(248, 250, 252, 0.25)" : "rgba(5, 11, 20, 0.16)";
    bgCtx.fillRect(0, 0, bgCanvas.width, bgCanvas.height);
    bgCtx.font = `${BG_FONT_SIZE}px var(--font-mono)`;
    bgColumns.forEach(col => {
        col.chars.forEach((char, idx) => {
            const yPos = col.y + idx * BG_FONT_SIZE;
            if (yPos > 0 && yPos < bgCanvas.height) {
                if (idx === col.chars.length - 1) {
                    bgCtx.fillStyle = isLight ? "rgba(2, 132, 199, 0.45)" : "rgba(56, 189, 248, 0.30)";
                } else {
                    bgCtx.fillStyle = isLight ? "rgba(2, 132, 199, 0.20)" : "rgba(56, 189, 248, 0.12)";
                }
                bgCtx.fillText(char, col.x, yPos);
            }
        });
        col.y += col.speed;
        if (col.y > bgCanvas.height) {
            col.y = -BG_FONT_SIZE * col.chars.length;
            col.speed = 1.5 + Math.random() * 2.0;
        }
        if (Math.random() > 0.97) {
            col.chars[Math.floor(Math.random() * col.chars.length)] = Math.random() > 0.5 ? "1" : "0";
        }
    });
    requestAnimationFrame(drawBgRain);
}

export function initBgRain() {
    window.addEventListener("resize", resizeBgCanvas);
    resizeBgCanvas();
    if (bgCanvas && bgCtx) requestAnimationFrame(drawBgRain);
}

// -----------------------------------------------------------------------
// 2. Mouse kinematics canvas
// -----------------------------------------------------------------------
const kinCanvas = document.getElementById("kinematicsCanvas");
const kinCtx = kinCanvas ? kinCanvas.getContext("2d") : null;
let mouseHistory = [];
let clickRipples = [];
let currentCanvasMouseX = -1;
let currentCanvasMouseY = -1;

export function initKinematicsCanvas() {
    function resizeCanvas() {
        if (!kinCanvas || !kinCtx) return;
        const rect = kinCanvas.getBoundingClientRect();
        const dpr = window.devicePixelRatio || 1;
        kinCanvas.width = rect.width * dpr;
        kinCanvas.height = (rect.height || 130) * dpr;
        kinCtx.scale(dpr, dpr);
    }
    window.addEventListener("resize", resizeCanvas);
    resizeCanvas();

    document.addEventListener("mousemove", (e) => {
        if (!kinCanvas) return;
        const rect = kinCanvas.getBoundingClientRect();
        currentCanvasMouseX = e.clientX - rect.left;
        currentCanvasMouseY = e.clientY - rect.top;
        mouseHistory.push({ x: currentCanvasMouseX, y: currentCanvasMouseY, age: 0 });
    });

    document.addEventListener("click", (e) => {
        if (!kinCanvas) return;
        const feed = document.getElementById("telemetryFeed");
        if (feed && feed.contains(e.target)) return;
        const rect = kinCanvas.getBoundingClientRect();
        clickRipples.push({ x: e.clientX - rect.left, y: e.clientY - rect.top, radius: 2, maxRadius: 30, alpha: 1.0 });
    });

    requestAnimationFrame(drawKinematics);
}

function drawKinematics() {
    if (!kinCanvas || !kinCtx) return;
    const isLight = document.documentElement.getAttribute("data-theme") === "light";

    if (mouseHistory.length > 1) {
        kinCtx.beginPath();
        kinCtx.strokeStyle = isLight ? "rgba(2, 132, 199, 0.6)" : "rgba(56, 189, 248, 0.3)";
        kinCtx.lineWidth = 2.5;
        kinCtx.lineCap = "round";
        kinCtx.lineJoin = "round";
        kinCtx.moveTo(mouseHistory[0].x, mouseHistory[0].y);
        for (let i = 1; i < mouseHistory.length; i++) kinCtx.lineTo(mouseHistory[i].x, mouseHistory[i].y);
        kinCtx.stroke();
    }

    mouseHistory.forEach(pt => pt.age++);
    mouseHistory = mouseHistory.filter(pt => pt.age < 25);

    if (currentCanvasMouseX >= 0 && currentCanvasMouseX <= kinCanvas.width &&
        currentCanvasMouseY >= 0 && currentCanvasMouseY <= kinCanvas.height) {
        kinCtx.beginPath();
        kinCtx.arc(currentCanvasMouseX, currentCanvasMouseY, 4, 0, 2 * Math.PI);
        kinCtx.fillStyle = "#38bdf8";
        kinCtx.shadowColor = "#38bdf8";
        kinCtx.shadowBlur = 10;
        kinCtx.fill();
        kinCtx.shadowBlur = 0;
    }

    clickRipples.forEach(ripple => {
        kinCtx.beginPath();
        kinCtx.arc(ripple.x, ripple.y, ripple.radius, 0, 2 * Math.PI);
        kinCtx.strokeStyle = `rgba(239, 68, 68, ${ripple.alpha})`;
        kinCtx.lineWidth = 1.5;
        kinCtx.stroke();
        ripple.radius += 1.5;
        ripple.alpha -= 0.04;
    });
    clickRipples = clickRipples.filter(ripple => ripple.alpha > 0);
    requestAnimationFrame(drawKinematics);
}

// -----------------------------------------------------------------------
// 3. SecOps real-time trust trend chart
// -----------------------------------------------------------------------
let _lastHistory = [];
let _lastThreshold = 50;

/**
 * Trust score over the most recent windows. Width follows the container, so the
 * chart fills the card at any window size and stays sharp on high-DPI screens.
 */
export function drawSecOpsChart(secopsHistory = _lastHistory, threshold = _lastThreshold) {
    _lastHistory = secopsHistory;
    _lastThreshold = threshold;
    const canvas = document.getElementById("secopsChart");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const width = Math.max(canvas.parentElement ? canvas.parentElement.clientWidth - 30 : 600, 200);
    const height = 140;
    const dpr = window.devicePixelRatio || 1;
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    const grid = isLight ? "rgba(15,23,42,0.10)" : "rgba(148,163,184,0.12)";
    const label = isLight ? "#475569" : "#94a3b8";
    const left = 34, right = 12, top = 12, bottom = 18;
    const plotW = width - left - right, plotH = height - top - bottom;
    const yOf = (v) => top + (1 - Math.max(0, Math.min(100, v)) / 100) * plotH;

    // Scale: 0 / 50 / 100
    ctx.font = "11px 'JetBrains Mono', monospace";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const v of [0, 50, 100]) {
        ctx.strokeStyle = grid;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(left, yOf(v)); ctx.lineTo(width - right, yOf(v)); ctx.stroke();
        ctx.fillStyle = label;
        ctx.fillText(String(v), left - 6, yOf(v));
    }

    // Accept/reject threshold
    ctx.setLineDash([5, 5]);
    ctx.strokeStyle = "rgba(245,158,11,0.7)";
    ctx.beginPath(); ctx.moveTo(left, yOf(threshold)); ctx.lineTo(width - right, yOf(threshold)); ctx.stroke();
    ctx.setLineDash([]);
    ctx.textAlign = "left";
    ctx.fillStyle = "rgba(245,158,11,0.9)";
    ctx.fillText(`threshold ${Math.round(threshold)}`, left + 6, yOf(threshold) - 9);

    const data = secopsHistory.filter((v) => Number.isFinite(v));
    if (data.length < 2) {
        ctx.textAlign = "center";
        ctx.fillStyle = label;
        ctx.fillText("Start a session and type — your trust score appears here every 5 seconds", left + plotW / 2, top + plotH / 2 + 22);
        return;
    }

    const step = plotW / Math.max(data.length - 1, 1);
    const xOf = (i) => left + i * step;

    // Area under the line
    const fill = ctx.createLinearGradient(0, top, 0, top + plotH);
    fill.addColorStop(0, isLight ? "rgba(2,132,199,0.22)" : "rgba(56,189,248,0.25)");
    fill.addColorStop(1, "rgba(56,189,248,0)");
    ctx.beginPath();
    ctx.moveTo(xOf(0), yOf(data[0]));
    data.forEach((v, i) => ctx.lineTo(xOf(i), yOf(v)));
    ctx.lineTo(xOf(data.length - 1), top + plotH);
    ctx.lineTo(xOf(0), top + plotH);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();

    // Line
    ctx.beginPath();
    data.forEach((v, i) => (i ? ctx.lineTo(xOf(i), yOf(v)) : ctx.moveTo(xOf(i), yOf(v))));
    ctx.strokeStyle = isLight ? "#0284c7" : "#38bdf8";
    ctx.lineWidth = 2.2;
    ctx.stroke();

    // Points: green above the threshold, red below
    data.forEach((v, i) => {
        ctx.beginPath();
        ctx.arc(xOf(i), yOf(v), 3.2, 0, 2 * Math.PI);
        ctx.fillStyle = v >= threshold ? "#10b981" : "#ef4444";
        ctx.fill();
    });

    // Latest value
    const last = data[data.length - 1];
    ctx.textAlign = "right";
    ctx.fillStyle = last >= threshold ? "#10b981" : "#ef4444";
    ctx.font = "bold 12px 'JetBrains Mono', monospace";
    ctx.fillText(`now ${last.toFixed(1)}`, width - right, top + 2);
    ctx.textAlign = "left";
    ctx.fillStyle = label;
    ctx.font = "11px 'JetBrains Mono', monospace";
    ctx.fillText(`last ${data.length} windows`, left, height - 6);
}

// -----------------------------------------------------------------------
// 4. Spotlight glow — cursor tracking per card
// -----------------------------------------------------------------------
export function initSpotlightGlow() {
    document.querySelectorAll(".card").forEach(card => {
        card.addEventListener("mousemove", (e) => {
            const rect = card.getBoundingClientRect();
            card.style.setProperty("--mouse-x", `${e.clientX - rect.left}px`);
            card.style.setProperty("--mouse-y", `${e.clientY - rect.top}px`);
        });
    });
}
