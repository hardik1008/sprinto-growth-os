import type { NextConfig } from "next";

// The browser only ever talks to this Next.js server. `/api/*` is proxied to FastAPI so the
// session cookie is same-origin and no provider credentials ever reach the client (ADR-0001).
const API_ORIGIN = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // The app is an authenticated, client-rendered workspace; every view depends on the session,
  // so Cache Components / Partial Prefetching add no value here and are left disabled.
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` }];
  },
  poweredByHeader: false,
};

export default nextConfig;
