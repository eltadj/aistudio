Write the shot list of episode {{ story.episode_number }}, "{{ story.title }}": {{ story.logline }}

Length: {{ story.target_seconds }} seconds in all, format {{ story.aspect }}.

{% if people %}
Characters (use these slugs):
{% for entry in people %}
- {{ entry.ref.slug }}: {{ entry.name }}{% if entry.description %}, {{ entry.description }}{% endif %}

{% endfor %}
{% endif %}
{% if things %}
Things a shot may show (use these slugs):
{% for entry in things %}
- {{ entry.ref.slug }}: {{ entry.name }}{% if entry.description %}, {{ entry.description }}{% endif %}

{% endfor %}
{% endif %}
{% if places %}
Places:
{% for entry in places %}
- {{ entry.ref.slug }}: {{ entry.name }}{% if entry.description %}, {{ entry.description }}{% endif %}

{% endfor %}
{% endif %}
Script, beat by beat:
{% for beat in beats %}

[{{ beat.id }}] scene {{ beat.scene }}, {{ beat.place }}, {{ beat.time_of_day }}{% if beat.weather %}, {{ beat.weather }}{% endif %} ({{ beat.purpose }})
{{ beat.summary }}
Cast: {{ beat.cast | join(", ") or "nobody" }}
{% for change in beat.changes %}
What it changes: {{ change }}
{% endfor %}
{% if beat.marks %}
Marks of the set: {{ beat.marks | join(", ") }}
{% endif %}
{% for line in beat.lines %}
- line {{ line.id }}, {{ line.speaker }}{% if line.delivery %} ({{ line.delivery }}){% endif %}, about {{ line.seconds }} s: "{{ line.text }}"
{% endfor %}
{% endfor %}

{% if note %}
The creator watched this list:
{% for shot in current %}
{{ loop.index }}. {{ shot.framing }}, {{ shot.seconds }} s: {{ shot.description }}
{% endfor %}

They ask: {{ note }}
Change what they ask for and keep the other shots as they are.

{% endif %}
For each shot, in the order of the script:
- beat_id: the beat it shows. Every beat has at least one shot.
- duration_s: between {{ rules.min_s }} and {{ rules.max_s }} seconds, long enough for the lines said in it. All the durations together make {{ story.target_seconds }} seconds.
- framing, move, lens_mm: the camera. yaw_deg: the side it looks from, 0 = facing the main character, -45 = their three-quarter left, 45 = three-quarter right, 90 or -90 = a profile, 180 = their back. pitch_deg: negative looks down, positive looks up.
- placements: who and what is seen, by slug, characters of the beat's cast and things only; mark: a mark of the set, or null; facing: where they look in the frame; action: what they do, a verb phrase in English, empty if they only stand there.
- line_ids: the lines said during the shot. Every line is said in exactly one shot of its beat, in order.
- description: one or two English sentences saying what is seen.
- intent: what the viewer must feel or understand, a few words in English.
- continuous_with_previous: true only when the same movement goes on without a cut from the shot before, in the same place.
