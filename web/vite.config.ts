import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The built page may load and call only its own address. Vite's dev server needs inline scripts.
const contentSecurityPolicy =
  "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'none'";

export default defineConfig({
  plugins: [
    react(),
    {
      name: "content-security-policy",
      apply: "build",
      transformIndexHtml: () => [
        { tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: contentSecurityPolicy }, injectTo: "head-prepend" },
      ],
    },
  ],
  // Keep the page's own Host, because the API refuses a write whose Origin and Host differ.
  server: { proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } } },
  test: { environment: "jsdom", setupFiles: "./src/test-setup.ts" },
});
