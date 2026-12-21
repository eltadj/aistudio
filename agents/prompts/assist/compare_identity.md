Compare one image with the official references of {{ name }}, a {{ kind_label }}{% if description %}: {{ description }}{% endif %}.

The first {{ count }} pictures are the approved references, in this order: {{ labels | join("; ") }}.
The last picture is the image to compare.

Say whether the last picture shows the same {{ kind_label }} as the references, aspect by aspect:
- `face`: shape, features, proportions, eyes, skin;
- `silhouette`: build, height, posture, proportions of the body;
- `hair`: cut, length, colour, texture;
- `clothes`: garments, colours, accessories;
- `style`: rendering, line, palette, lighting treatment.

For each aspect, give exactly one entry:
- `aspect`: one of face, silhouette, hair, clothes, style;
- `verdict`: `same` if it matches the references, `differs` if it does not, `unclear` if the picture does not show it well enough (back view, cropped, too small);
- `note`: one or two sentences in {{ language_name }} naming what you see and, when it differs, what exactly differs and in which reference you see it.

Then `summary`: two sentences at most in {{ language_name }}, saying what a person should check before deciding.

Describe only what you see. Give no score, percentage or confidence level: the decision belongs to a person, who will look at the images side by side.
