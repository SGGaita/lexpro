/** @type {import('next').NextConfig} */
const nextConfig = {
  /* config options here */
  reactStrictMode: true,
  output: 'standalone',
  // Clickable HTML prototype lives in public/prototype/index.html
  async redirects() {
    return [{ source: '/prototype', destination: '/prototype/index.html', permanent: false }];
  },
  // For local runs and end-to-end tests: send /api to a FastAPI server so the browser
  // sees one origin, as it does on Vercel and behind Nginx. Unset in production.
  // Security headers for pages (the API sets its own). The CSP allows only this site,
  // Google Fonts and Sentry; the static /prototype keeps its inline scripts.
  async headers() {
    const isProd = process.env.NODE_ENV === "production";
    const csp = [
      "default-src 'self'",
      `script-src 'self'${isProd ? "" : " 'unsafe-eval' 'unsafe-inline'"}`,
      "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",   // MUI/Emotion inject styles
      "font-src 'self' data: https://fonts.gstatic.com",
      "img-src 'self' data: blob: https://www.google.com",
      "connect-src 'self' https://*.ingest.sentry.io https://*.ingest.us.sentry.io https://*.ingest.de.sentry.io",
      "object-src 'self' blob:",   // fee note PDFs open from a blob URL
      "frame-src 'self' blob:",
      "frame-ancestors 'none'",
      "base-uri 'self'",
      "form-action 'self'",
    ].join("; ");
    const common = [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
    ];
    return [
      { source: "/:path((?!api/|prototype).*)", headers: [...common, { key: "X-Frame-Options", value: "DENY" },
        { key: "Content-Security-Policy", value: csp }] },
      { source: "/prototype/:path*", headers: [...common, { key: "X-Frame-Options", value: "SAMEORIGIN" }] },
    ];
  },
  async rewrites() {
    const target = process.env.API_PROXY_URL;
    return target ? [{ source: '/api/:path*', destination: `${target}/api/:path*` }] : [];
  },
};

export default nextConfig;
