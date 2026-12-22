"use client";

import { AudioLines } from "lucide-react";
import { useRouter } from "next/navigation";
import { AudioPlayer } from "@/components/media/audio-player";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useCapsuleBoard } from "@/lib/capsule-queries";
import { chosenVoice, spokenLineOf } from "@/lib/voice";
import { useNewVoiceExploration, useVoiceExploration } from "@/lib/voice-queries";

/**
 * Tab « Voix » of a character's sheet (S10, L2-07): the voice that is theirs, and the way to
 * the voice studio: the step of their journey, else a studio of their own.
 */
export function EntityVoice({
  entity,
  universeId,
  universeSlug,
}: {
  entity: { id: string; slug: string; name: string };
  universeId: string | undefined;
  universeSlug: string;
}) {
  const router = useRouter();
  const board = useCapsuleBoard(entity.id);
  const voice = chosenVoice(board.data ?? []);
  const line = voice && spokenLineOf(voice.asset);
  const explorations = useVoiceExploration(universeId, entity.id);
  const create = useNewVoiceExploration(universeId);
  const open = () => {
    const lab = `/u/${universeSlug}/lab`;
    const studio = explorations.data?.find((x) => x.kind === "voice") ?? explorations.data?.[0];
    if (studio) {
      router.push(`${lab}/${studio.id}${studio.kind === "voice" ? "" : "?step=11"}`);
    } else {
      create.mutate(entity, { onSuccess: (x) => router.push(`${lab}/${x.id}`) });
    }
  };
  const failure = board.error ?? explorations.error ?? create.error;
  return (
    <section aria-label={`Voix de ${entity.name}`} className="max-w-2xl space-y-4">
      {voice ? (
        <div data-testid="entity-voice" data-asset-id={voice.asset.id} className="space-y-2">
          {line && <p className="text-sm text-ink-muted">« {line} »</p>}
          <AudioPlayer
            src={assetContentUrl(voice.asset.id)}
            durationMs={voice.asset.duration_ms}
            label={`Voix de ${entity.name}`}
          />
        </div>
      ) : (
        board.isSuccess && (
          <p className="text-sm text-ink-muted">
            {entity.name} n’a pas encore de voix. Elle servira à toutes ses répliques.
          </p>
        )
      )}
      <Button
        variant={voice ? "outline" : undefined}
        data-testid="open-voice-studio"
        disabled={!explorations.isSuccess || create.isPending}
        onClick={open}
      >
        <AudioLines aria-hidden="true" />
        {voice ? "Changer de voix" : "Trouver sa voix"}
      </Button>
      {failure && (
        <p role="alert" className="text-sm text-danger">
          {failure.message}
        </p>
      )}
    </section>
  );
}
