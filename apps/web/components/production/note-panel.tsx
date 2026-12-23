"use client";

import { X } from "lucide-react";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { useNoteTake } from "@/lib/episode-queries";
import type { MediaItem } from "@/lib/media";
import { type Defect, clipTime, defectWhere } from "@/lib/quality";
import { toast } from "@/lib/toast";
import { type Zone, NO_ZONE, momentOf } from "@/lib/zone";
import { ZoneRange, ZoneShapes } from "@/components/media/zone-tools";
import { RepairForm } from "./repair-take";

/**
 * « Signaler un défaut » on a take (docs/plan.md 16, S16; M7-02): when, where, and what it
 * should be. The note is a defect like the studio's; its repairs follow, each with its price.
 */
export function NotePanel({
  take,
  zone,
  onZone,
  onClose,
  onLaunched,
}: {
  take: NonNullable<MediaItem["take"]>;
  zone: Zone;
  onZone: (zone: Zone) => void;
  onClose: () => void;
  onLaunched: () => void;
}) {
  const [noted, setNoted] = useState<Defect | null>(null);
  return (
    <aside
      aria-label="Signaler un défaut"
      data-testid="note-panel"
      data-noted={noted?.id}
      className="flex w-96 shrink-0 flex-col gap-4 overflow-y-auto border-l border-line bg-panel p-4 text-sm"
    >
      <header className="flex items-center gap-2">
        <h2 className="mr-auto font-semibold">Signaler un défaut</h2>
        <Button variant="ghost" size="icon-xs" aria-label="Fermer la note" onClick={onClose}>
          <X aria-hidden="true" />
        </Button>
      </header>
      {noted ? (
        <>
          <div className="rounded-chip bg-raised p-3" data-testid="noted">
            <p className="text-xs text-ink-muted">Note enregistrée · {defectWhere(noted)}</p>
            <p>{noted.description}</p>
          </div>
          <RepairForm
            episodeId={take.episodeId}
            takeId={take.id}
            defects={[noted.id]}
            lines={take.lines}
            precise={false}
            onLaunched={() => {
              toast("Réparation lancée : la nouvelle prise arrive à côté de celle-ci.", "info");
              onLaunched();
            }}
          />
          <Button
            variant="ghost"
            onClick={() => {
              setNoted(null);
              onZone({ ...NO_ZONE, atMs: zone.atMs });
            }}
          >
            Signaler autre chose
          </Button>
        </>
      ) : (
        <NoteForm take={take} zone={zone} onZone={onZone} onNoted={setNoted} />
      )}
    </aside>
  );
}

function NoteForm({
  take,
  zone,
  onZone,
  onNoted,
}: {
  take: NonNullable<MediaItem["take"]>;
  zone: Zone;
  onZone: (zone: Zone) => void;
  onNoted: (defect: Defect) => void;
}) {
  const id = useId();
  const [text, setText] = useState("");
  const [about, setAbout] = useState<"image" | "voice">("image");
  const note = useNoteTake();
  const voice = about === "voice";
  const send = () => {
    if (!text.trim() || note.isPending) return;
    void note
      .mutateAsync({
        takeId: take.id,
        text: text.trim(),
        about,
        region: momentOf(voice ? { ...zone, points: [] } : zone),
      })
      .then(onNoted, () => undefined); // shown below
  };
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
      className="flex flex-1 flex-col gap-4"
    >
      <section className="flex flex-col gap-1.5">
        <h3 className="text-xs text-ink-muted">Quand</h3>
        {zone.range ? (
          <ZoneRange zone={zone} onZone={onZone} whole="" clear="Un seul moment" />
        ) : (
          <>
            <p data-testid="note-moment" data-at={zone.atMs} className="tabular-nums">
              À {clipTime(zone.atMs / 1000)}, l’image affichée
            </p>
            <p className="text-xs text-ink-muted">
              Pour un passage, utilisez « Début ici » et « Fin ici » sous la vidéo.
            </p>
          </>
        )}
      </section>
      {take.lines.length > 0 && (
        <fieldset className="flex items-center gap-4">
          <legend className="mb-1.5 text-xs text-ink-muted">Ce qui ne va pas</legend>
          {(
            [
              ["image", "L’image"],
              ["voice", "La voix"],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="flex items-center gap-1.5">
              <input
                type="radio"
                name={`${id}-about`}
                value={value}
                checked={about === value}
                onChange={() => setAbout(value)}
                className="accent-[var(--color-accent)]"
              />
              {label}
            </label>
          ))}
        </fieldset>
      )}
      {!voice && (
        <section className="flex flex-col gap-1.5">
          <h3 className="text-xs text-ink-muted">
            Où (facultatif) : dessinez l’endroit sur l’image
          </h3>
          <ZoneShapes zone={zone} onZone={onZone} />
        </section>
      )}
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-text`} className="text-xs text-ink-muted">
          Ce que l’on doit {voice ? "entendre" : "voir"}
        </label>
        <textarea
          id={`${id}-text`}
          rows={3}
          autoFocus
          maxLength={2000}
          value={text}
          placeholder={
            voice ? "La même phrase, plus doucement." : "Mira tient le parapluie de la main droite."
          }
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              send();
            }
          }}
          className="w-full rounded-chip border border-line-strong bg-canvas px-3 py-2 text-ink"
        />
      </div>
      {note.isError && (
        <p role="alert" className="text-xs text-danger">
          La note n’est pas enregistrée : {note.error.message}
        </p>
      )}
      <Button type="submit" data-testid="save-note" disabled={!text.trim() || note.isPending}>
        Enregistrer et voir les réparations
      </Button>
      <p className="text-xs text-ink-muted">
        Enregistrer ne coûte rien. Le prix de chaque réparation s’affiche ensuite.
      </p>
    </form>
  );
}
