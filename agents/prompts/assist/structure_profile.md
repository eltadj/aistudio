Structure this {{ kind_label }} into a profile.

{% if current %}
Current profile (revision {{ current.revision }}):
{{ current.json }}

{% endif %}
Description by the creator:
{{ description or "(none: work from the images)" }}
{% if images %}

{{ images }} image(s) imported by the creator come first in this message: use them for shapes, colours and details.
{% endif %}

Fill:
- name: the best name; names: up to 3 other possible names.
- logline: one sentence on who or what it is.
{% if kind == "location" %}
- core: the permanent features that must never drift, as key/value pairs with these keys: architecture, layout, materials, light (its fixed sources), elements (doors, windows and furniture that stay in place).
- surface: what may change between scenes, with these keys: time, weather, objects (movable ones).
{% elif kind == "prop" %}
- core: what makes this object recognisable and must never drift, as key/value pairs with these keys: shape, materials, size (its real size, and beside a hand), signature (the detail that makes it unique), function.
- surface: what may change between scenes, with these keys: condition (worn, wet, broken), content.
{% elif kind == "outfit" %}
- core: what makes this outfit recognisable and must never drift, as key/value pairs with these keys: pieces (each garment, head to toe), cut, materials, signature (the detail that makes it unique).
- surface: what may change between scenes, with these keys: condition (wet, torn, dirty), accessories.
{% else %}
- core: the identity core that must never drift, as key/value pairs (silhouette, face, proportions, signature details).
- surface: what may change between scenes (default outfit, hair, accessories).
{% endif %}
- palette: 3 to 6 colours as #RRGGBB.
- personality: a few words (empty for an object or place).
- voice_brief: how it sounds, if it speaks (else empty).
- donts: visual prohibitions that keep it on model ("never glasses").
- tags: up to 8 short tags.
{% if kind == "location" %}
- generation_prompt: a base image prompt in English that draws the place alone, without characters.
{% elif kind == "prop" %}
- generation_prompt: a base image prompt in English that draws the object alone, complete in the frame, on a neutral background, without any hand or character.
{% elif kind == "outfit" %}
- generation_prompt: a base image prompt in English that describes the outfit only, head to toe, as worn; do not describe who wears it.
{% else %}
- generation_prompt: a base image prompt in English that draws it on a neutral background.
{% endif %}
