import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function nextConfig(phase: string): NextConfig {
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    const backendPort = process.env.API_PORT || process.env.PORT || process.env.BACKEND_PORT || "8000";
    const backendUrl = (process.env.AMDL_API_URL || `http://127.0.0.1:${backendPort}`).replace(/\/+$/, "");
    return {
      images: { unoptimized: true },
      async rewrites() {
        return [
          {
            source: "/api/:path*",
            destination: `${backendUrl}/api/:path*`,
          },
        ];
      },
    };
  }

  return {
    output: "export",
    images: { unoptimized: true },
  };
}
