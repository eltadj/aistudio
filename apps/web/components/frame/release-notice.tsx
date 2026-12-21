"use client";

import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApiVersion } from "@/lib/queries";
import { CONSOLE_RELEASE, releaseMismatch, shortRelease } from "@/lib/release";

/**
 * Says when the console and the API run different commits (ST-04): during a release the API
 * goes first, then the console; a page loaded in between should be reloaded.
 */
export function ReleaseNotice() {
  const version = useApiVersion();
  return <ReleaseNoticeView consoleRelease={CONSOLE_RELEASE} apiRelease={version.data?.release} />;
}

export function ReleaseNoticeView({
  consoleRelease,
  apiRelease,
  onReload = () => window.location.reload(),
}: {
  consoleRelease: string | null | undefined;
  apiRelease: string | null | undefined;
  onReload?: () => void;
}) {
  if (!releaseMismatch(consoleRelease, apiRelease)) return null;
  return (
    <div
      role="status"
      data-testid="release-notice"
      className="flex items-center gap-3 border-b border-cost/40 bg-cost-soft px-4 py-2 text-sm text-ink"
    >
      <p className="flex-1">
        Mise à jour en cours : l’interface ({shortRelease(consoleRelease!)}) et le serveur (
        {shortRelease(apiRelease!)}) n’ont pas encore la même version. Rechargez la page dans une ou
        deux minutes.
      </p>
      <Button size="sm" variant="outline" onClick={onReload}>
        <RefreshCw aria-hidden />
        Recharger
      </Button>
    </div>
  );
}
