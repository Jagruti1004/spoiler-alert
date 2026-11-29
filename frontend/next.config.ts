import type { NextConfig } from "next";

// Fully static site: `next build` writes plain HTML/JS/CSS to ./out, served by Vercel's CDN.
// All game logic lives in the FastAPI backend; the browser only talks to it over HTTPS.
const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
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
