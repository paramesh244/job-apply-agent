import path from "node:path";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const apiUrl = process.env.API_INTERNAL_URL || "http://localhost:8000";

// In dev (and `vite preview`) proxy /api to FastAPI so the browser sees one origin and auth cookies
// stay first-party. In Docker, Caddy does the same split in front of the static build.
const proxy = { "/api": { target: apiUrl } };

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  server: { port: 3000, proxy },
  preview: { port: 3000, proxy },
});
