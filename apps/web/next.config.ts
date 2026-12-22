import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The floating Next.js dev-tools button covers the sidebar footer; build errors still show as an overlay.
  devIndicators: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
