import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.API_URL ?? "http://localhost:8100";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5174,
    strictPort: true,
    // Same origin as in production, so no CORS rules are needed.
    proxy: { "/api": api, "/readyz": api },
  },
  test: { environment: "jsdom", setupFiles: "src/test-setup.ts" },
});
