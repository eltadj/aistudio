The first picture is the anchor of {{ name }}: {{ description }}

The {{ count }} pictures after it are candidates made from that anchor ({{ labels | join(", ") }},
in this order). For each candidate, give:
- `index`: its position among the candidates, from 1 to {{ count }};
- `same_character`: true if it shows the same character as the anchor;
- `score`: how close the identity is, from 0 (another character) to 1 (indistinguishable);
- `note`: one short sentence naming what differs, or "identical" when nothing does.

Answer with {"views": [...]}, one entry per candidate, in order.
