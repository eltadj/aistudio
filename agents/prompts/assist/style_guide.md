The {{ images }} image(s) given are about to become the official style of the universe "{{ name }}".
Write the guide that lets anyone draw the next image in exactly this style.

{% if current %}
The current guide, to update where the images say otherwise:
{{ current }}

{% endif %}
- guide: {{ guide_chars[0] }} to {{ guide_chars[1] }} characters, in {{ language_name }}, short sentences:
  line and shapes, palette (name the main colours), light, texture and technique, framing
  habits, then what to avoid. Describe only the style you see, never the subject of the
  images. Never name an artist, a studio or a film.
