/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Monolith deploy: FastAPI (app/app.py) serves the built bundle from ../app/static — index.html at / and as the SPA
// fallback; hashed assets under /_app so they never collide with a route.
// Local dev: Vite on :5173 proxies /api to the backend on :8000.
export default defineConfig({
  base: "/",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../app/static",
    assetsDir: "_app",
    emptyOutDir: true,
    chunkSizeWarningLimit: 900,
  },
  server: { port: 5173, proxy: { "/api": { target: "http://localhost:8000", changeOrigin: true } } },
  preview: { port: 5173 },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    restoreMocks: true,
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
    testTimeout: 20000,
  },
});
