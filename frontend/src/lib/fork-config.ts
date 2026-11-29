export const isClipMobileFork = process.env.NEXT_PUBLIC_CLIP_MOBILE_FORK === "true";

export function isClipMobileConfigured() {
  return Boolean(
    process.env.DATABASE_URL?.trim() &&
      process.env.BACKEND_INTERNAL_URL?.trim() &&
      process.env.BETTER_AUTH_SECRET?.trim() &&
      process.env.BACKEND_AUTH_SECRET?.trim(),
  );
}
