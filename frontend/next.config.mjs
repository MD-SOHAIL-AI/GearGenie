import { PHASE_DEVELOPMENT_SERVER } from "next/constants.js";

// Production is a static export served by FastAPI (one server, one port).
// In development, /api is proxied to the FastAPI server on port 8000.
export default function config(phase) {
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    return {
      rewrites: async () => [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/api/:path*" }],
      experimental: { proxyTimeout: 180_000 },
    };
  }
  return { output: "export", images: { unoptimized: true } };
}
