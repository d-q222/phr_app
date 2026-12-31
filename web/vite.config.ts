import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

process.env.VITE_VERSION ??= "local";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } } },
  test: { environment: "jsdom", setupFiles: "./src/test-setup.ts" },
});
