/** @type {import('next').NextConfig} */
const nextConfig = {
  // Fully static: the dashboard renders a bundled run file, so there is
  // nothing to compute at request time and the Vercel deploy is free forever.
  output: "export",
  // /console -> console/index.html, so plain static file servers route it.
  trailingSlash: true,
};

export default nextConfig;
