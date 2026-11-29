import { DEFAULT_SITE_URL, GITHUB_URL } from "@/lib/site";

export function ForkCredits({ spanish }: { spanish: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted-foreground">
      <span>{spanish ? "Versión modificada de SupoClip." : "Modified version based on SupoClip."}</span>
      <a href={GITHUB_URL} className="underline underline-offset-4">
        {spanish ? "Repositorio original" : "Original repository"}
      </a>
      <a href={DEFAULT_SITE_URL} className="underline underline-offset-4">
        {spanish ? "Sitio oficial" : "Official website"}
      </a>
    </div>
  );
}
