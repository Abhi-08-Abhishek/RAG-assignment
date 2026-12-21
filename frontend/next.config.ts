import type { NextConfig } from "next";

const origin = process.env.API_INTERNAL_ORIGIN;
if (!origin || !/^https?:$/.test(new URL(origin).protocol) || new URL(origin).origin !== origin) {
  throw new Error("Set API_INTERNAL_ORIGIN in frontend/.env to the backend origin without a trailing slash.");
}

const config: NextConfig = {
  devIndicators: false,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: origin + "/api/v1/:path*" }];
  },
};
export default config;
