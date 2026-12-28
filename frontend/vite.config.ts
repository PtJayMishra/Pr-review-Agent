import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // In development the browser talks to Vite only, so cookies behave as in production.
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  // The server's content security policy does not allow data: fonts.
  build: { assetsInlineLimit: 0 },
  test: { environment: "jsdom", globals: true, setupFiles: "./src/test-setup.ts" },
});
