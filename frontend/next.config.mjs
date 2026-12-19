/** @type {import('next').NextConfig} */
const nextConfig = {
  /* config options here */
  reactStrictMode: true,
  output: 'standalone',
  // Clickable HTML prototype lives in public/prototype/index.html
  async redirects() {
    return [{ source: '/prototype', destination: '/prototype/index.html', permanent: false }];
  },
};

export default nextConfig;
