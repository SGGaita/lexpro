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
  async rewrites() {
    const target = process.env.API_PROXY_URL;
    return target ? [{ source: '/api/:path*', destination: `${target}/api/:path*` }] : [];
  },
};

export default nextConfig;
