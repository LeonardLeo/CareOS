/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // The admin app never talks to the API from the browser directly. Requests go through
  // Next route handlers so the access token stays in an httpOnly cookie and is never
  // readable by page JavaScript — see src/lib/session.ts.
  // Keep the API address server-side and resolve it at runtime. Next config env
  // entries are compiled into the bundle and cannot be changed after a build.
};
export default nextConfig;
