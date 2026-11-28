import type { NextConfig } from "next";

const csp = [
  "default-src 'self'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
  "object-src 'none'", "img-src 'self' data:", "font-src 'self'", "connect-src 'self'",
  "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'", "upgrade-insecure-requests"
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  { key: "Cache-Control", value: "no-store" }
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async headers() { return [{ source: "/(.*)", headers: securityHeaders }]; }
};
export default nextConfig;
