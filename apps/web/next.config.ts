import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // The dev badge sits over the foot of the navigation; errors still show their overlay.
  devIndicators: false,
  transpilePackages: ["@studio/ts-types"],
  // The visual suite (playwright.visual.config.ts) builds apart from the dev server.
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
  // Routes of M2-05 and of the first plan (docs/plan.md 17.2), kept working for old links.
  redirects() {
    return [
      { source: "/u/:universe/canon", destination: "/u/:universe/library", permanent: true },
      {
        source: "/u/:universe/canon/:entity",
        destination: "/u/:universe/library/:entity",
        permanent: true,
      },
      { source: "/review", destination: "/inbox?tab=takes", permanent: true },
      { source: "/change-sets", destination: "/inbox?tab=canon", permanent: true },
      {
        source: "/u/:universe/story",
        destination: "/u/:universe/world?tab=story",
        permanent: true,
      },
      {
        source: "/u/:universe/rules",
        destination: "/u/:universe/world?tab=rules",
        permanent: true,
      },
    ];
  },
};

export default nextConfig;
