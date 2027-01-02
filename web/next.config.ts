import type { NextConfig } from "next";

// Pages may not be framed by other sites, except /embed/* (the "Trending now" widget).
const security = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

const config: NextConfig = {
  output: "standalone", // small self-contained server for the Docker image
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/((?!embed).*)",
        headers: [...security, { key: "Content-Security-Policy", value: "frame-ancestors 'none'" }],
      },
      {
        source: "/embed/:path*",
        headers: [...security, { key: "Content-Security-Policy", value: "frame-ancestors *" }],
      },
      {
        source: "/widget.js",
        headers: [{ key: "Cache-Control", value: "public, max-age=3600" }],
      },
    ];
  },
};

export default config;
