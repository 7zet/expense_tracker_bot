/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// Dev: `npm run dev` serves on :5173 and proxies /api to the API container (host port 8100).
// Prod: `npm run build` → dist/, served by Caddy next to /api (same origin, no CORS).
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, ".", "VITE_");
  if (command === "build" && env.VITE_DEV_INIT_DATA) {
    // The mock initData is a local-dev convenience only; never let it near a real build.
    throw new Error("VITE_DEV_INIT_DATA must not be set for production builds");
  }
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: { "/api": env.VITE_API_PROXY ?? "http://localhost:8100" },
    },
    build: { target: "es2022", sourcemap: false, chunkSizeWarningLimit: 700 },
    test: { environment: "node", include: ["src/**/*.test.ts"] },
  };
});
