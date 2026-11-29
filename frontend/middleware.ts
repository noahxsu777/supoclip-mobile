import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { isClipMobileConfigured, isClipMobileFork } from "./src/lib/fork-config";

const PUBLIC_FILE = /\.(.*)$/;
const PUBLIC_FORK_PAGES = new Set(["/", "/demo", "/examples", "/faq", "/blog", "/changelog", "/status", "/privacy", "/terms"]);

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (isClipMobileFork && !isClipMobileConfigured()) {
    if (pathname === "/api/auth/get-session") return NextResponse.json(null);
    if (pathname === "/api/examples") return NextResponse.next();
    if (pathname.startsWith("/api/")) {
      return NextResponse.json({ error: "Processing backend setup is required." }, { status: 503 });
    }
    if (
      !PUBLIC_FORK_PAGES.has(pathname) && !pathname.startsWith("/blog/") &&
      !pathname.startsWith("/_next/") && !PUBLIC_FILE.test(pathname)
    ) {
      return NextResponse.redirect(new URL("/", request.url));
    }
  }

  const isLandingOnlyModeEnabled =
    process.env.NEXT_PUBLIC_LANDING_ONLY_MODE === "true";

  if (!isLandingOnlyModeEnabled) {
    return NextResponse.next();
  }

  if (
    pathname === "/" ||
    pathname === "/status" ||
    pathname.startsWith("/_next") ||
    pathname.startsWith("/api/billing/webhook") ||
    pathname.startsWith("/ingest/") ||
    // Opt-outs (including mailbox one-click POSTs) must work in every mode.
    pathname === "/email/product-updates/unsubscribe" ||
    PUBLIC_FILE.test(pathname)
  ) {
    return NextResponse.next();
  }

  if (pathname.startsWith("/api")) {
    return NextResponse.json(
      { error: "SupoClip is in landing-page-only mode." },
      { status: 503 }
    );
  }

  const url = request.nextUrl.clone();
  url.pathname = "/";
  url.search = "";
  return NextResponse.redirect(url);
}

export const config = {
  matcher: "/:path*",
};
