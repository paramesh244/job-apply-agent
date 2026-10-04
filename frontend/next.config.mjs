import path from "node:path";
import { fileURLToPath } from "node:url";

const apiUrl = process.env.API_INTERNAL_URL || "http://localhost:8000";

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // Pin the tracing root to this app (a stray lockfile higher up would otherwise be picked).
  outputFileTracingRoot: path.dirname(fileURLToPath(import.meta.url)),
  // In dev (and as a fallback in Docker) proxy /api to FastAPI so the browser sees one origin
  // and auth cookies stay first-party.
  async redirects() {
    return [{ source: "/engine", destination: "/agent", permanent: true }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
};

export default nextConfig;
