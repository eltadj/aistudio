Propose {{ count }} directions for {{ name }}, a place, before any image of it is made.

{% if profile %}
Profile:
{{ profile }}

{% endif %}
{% if notes %}
Notes from the creator:
{{ notes }}

{% endif %}
Each direction must be a genuinely different take on the same place, not the same picture
with another adjective: change the architecture, the composition, the mood or the light, and
give each direction a different main axis. Keep what the profile fixes (its core) in every
direction.

For each direction:
- axis: the main thing it changes: architecture, composition, mood or light.
- title: two to four words, in {{ language_name }}.
- pitch: one sentence in {{ language_name }} saying what makes it different.
- prompt: an English image prompt of {{ prompt_chars[0] }} to {{ prompt_chars[1] }} characters
  that draws the place alone, without characters, as a wide establishing shot.
