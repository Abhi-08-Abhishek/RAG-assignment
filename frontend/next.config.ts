import type { NextConfig } from "next";

const config: NextConfig = {
  devIndicators: false,
  output: process.env.NEXT_STANDALONE === "1" ? "standalone" : undefined,
  // Leave room for multipart headers around the API's 10 MB PDF limit.
  experimental: { proxyClientMaxBodySize: "11mb" },
};
export default config;
