/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// Served by the FastAPI app at /console (backend/main.py). In development, `npm run dev`
// proxies API calls to the backend on :8000, so both run on one origin as in production.
const API = process.env.TRUSTGUARD_API ?? "http://127.0.0.1:8000";
const proxied = ["/admin", "/session", "/auth", "/health", "/ready", "/live"];

export default defineConfig({
  base: "/console/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy: Object.fromEntries(proxied.map((p) => [p, API])) },
  build: { outDir: "dist", sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    globals: true,
    testTimeout: 15_000,
  },
});
