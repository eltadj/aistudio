Rank {{ count }} concept images of {{ name }}, a {{ kind_label }}, from the most faithful to the brief to the least. They come first in this message, in order: image 1 is index 1.

What was asked:
{% if logline %}
- in one line: {{ logline }}
{% endif %}
{% for key, value in traits %}
- {{ key }}: {{ value }}
{% endfor %}
{% if palette %}
- palette: {{ palette | join(", ") }}
{% endif %}
{% if donts %}
- never: {{ donts | join("; ") }}
{% endif %}
{% if not logline and not traits %}
- {{ description }}
{% endif %}

Judge, in this order: what must never appear; the traits asked; one single readable subject, whole in the frame; how well it can be drawn again from other angles; the style of the universe.

Give `ranking`, exactly one entry per image, best first:
- `index`: the image's number;
- `reason`: one short sentence in {{ language_name }} saying what decides, naming what you see.

Give no score. A person can always choose another image.
