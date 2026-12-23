import type { EntityRef, Names, Story } from "@/lib/episode";

/** How a reference to an entity is said. */
export const nameIn = (names: Names) => (ref: EntityRef) => names.get(ref.entity_id) ?? ref.slug;

/** The whole script, to read at a glance. */
export function StoryOutline({ story, names }: { story: Story; names: Names }) {
  const nameOf = nameIn(names);
  return (
    <ol className="space-y-3" data-testid="script-outline">
      {story.scenes.map((scene, i) => (
        <li key={scene.scene_id} className="space-y-1.5">
          <p className="text-xs font-semibold text-ink-muted">
            Scène {i + 1}, {nameOf(scene.location)}
          </p>
          {scene.beats.map((beat) => (
            <div key={beat.beat_id} className="space-y-0.5">
              <p>{beat.summary}</p>
              {beat.dialogue.map((l) => (
                <p key={l.line_id} className="border-l-2 border-line pl-2">
                  <span className="font-medium">{nameOf(l.speaker)}</span> : {l.text}
                </p>
              ))}
            </div>
          ))}
        </li>
      ))}
    </ol>
  );
}
