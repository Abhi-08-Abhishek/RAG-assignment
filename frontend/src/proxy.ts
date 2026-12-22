import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  // Resolve the private API origin at runtime so one image works across environments.
  const origin = process.env.API_INTERNAL_ORIGIN;
  if (!origin || !/^https?:$/.test(new URL(origin).protocol) || new URL(origin).origin !== origin) {
    throw new Error("Set API_INTERNAL_ORIGIN to the backend origin without a trailing slash.");
  }
  const target = new URL(origin);
  target.pathname = request.nextUrl.pathname;
  target.search = request.nextUrl.search;
  return NextResponse.rewrite(target);
}

export const config = { matcher: "/api/v1/:path*" };
