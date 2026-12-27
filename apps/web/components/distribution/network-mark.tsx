import type { NetworkId } from "@/lib/distribution";
import { cn } from "@/lib/utils";

const MARK: Record<NetworkId, string> = {
  tiktok: "TT",
  instagram: "IG",
  youtube: "YT",
  facebook: "FB",
  x: "X",
};

/** Two letters in a square, always beside the name of the network. */
export function NetworkMark({ network, className }: { network: NetworkId; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-9 shrink-0 items-center justify-center rounded-card border border-line-strong bg-raised text-xs font-semibold text-ink",
        className,
      )}
    >
      {MARK[network]}
    </span>
  );
}
