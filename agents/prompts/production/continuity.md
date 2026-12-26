Write the continuity sheet of episode {{ story.episode_number }}, "{{ story.title }}": {{ story.logline }}

{% if pictures %}
Official images, in this order:
{% for p in pictures %}
- picture {{ loop.index }}: {{ p }}
{% endfor %}

{% endif %}
Who is seen (use these slugs):
{% for p in people %}
- {{ p.slug }}: {{ p.name }}{% if p.look %}, {{ p.look }}{% endif %}

  approved outfits: usual{% for o in p.outfits %}, {{ o.slug }} ({{ o.name }}){% endfor %}

{% endfor %}
{% if things %}
Things of the canon:
{% for t in things %}
- {{ t.slug }}: {{ t.name }}{% if t.look %}, {{ t.look }}{% endif %}

{% endfor %}
{% endif %}
Places:
{% for p in places %}
- {{ p.slug }}: {{ p.name }}{% if p.look %}, {{ p.look }}{% endif %}

{% if p.plan %}
  its stage, in metres (x to the right, z towards whoever looks at the open side): {{ p.plan }}
{% endif %}
{% endfor %}

The script and its shots:
{% for s in shots %}

[{{ s.id }}] scene {{ s.scene }}, {{ s.place }}, {{ s.time_of_day }}{% if s.weather %}, {{ s.weather }}{% endif %}, {{ s.seconds }} s{% if s.goes_on %}, the same movement goes on from the shot before{% endif %}

{% if s.beat %}
Beat: {{ s.beat }}
{% endif %}
{% for change in s.changes %}
The script says: {{ change }}
{% endfor %}
Camera: {{ s.camera }}
Seen: {{ s.description }}
{% for p in s.people %}
- {{ p.slug }}{% if p.mark %} at {{ p.mark }}{% endif %}{% if p.action %}: {{ p.action }}{% endif %}{% if p.wears %} (the canon says they wear {{ p.wears }}){% endif %}

{% endfor %}
{% for line in s.lines %}
- {{ line.speaker }} says: "{{ line.text }}"
{% endfor %}
{% endfor %}

{% if current %}
The sheet the creator has now:
{{ current }}

They ask: {{ note }}
Change what they ask for and keep the rest word for word.

{% elif note %}
The creator asks: {{ note }}

{% endif %}
Write:
- looks: somebody from head to toe for as long as nothing changes them. `clothes`: every garment, its colour, its cut, its length, how it fastens and on which side. `shoes`: the shoes, or bare feet. `hair`: its length, its parting, how it is worn. `jewellery`: each piece and the side it is on, or "none". `name`: a few words for the creator. `outfit`: the approved outfit it is, `usual` for the clothes of their official image, or `missing` when the story needs clothes no approved image shows. When the canon names an outfit that is not approved, it is `usual` if their official image already shows it, else `missing`. Never dress somebody in what does not suit the moment because it is the only outfit there is: somebody asleep, in the bath or in the rain is dressed for it, and it is `missing` if need be. Somebody who dresses in front of us has one look before and another after, both described whole.
- rooms: each place once. `layout`: where each big piece of furniture, door, window, mirror and picture stands, wall by wall, as somebody sees it who stands at one point you name. Take it from the images of the place; where they say nothing, decide, once and for all.
- shots: one line per shot, in the same order.
  - looks: the look of each person on screen when the shot opens.
  - hands: for each person whose hands matter, what each hand holds or touches on the first image (`opens`) and on the last (`ends`). What a hand holds at the end of a shot, it holds at the start of the next one that follows directly.
  - things: the objects that count, where they are and in which state (a cup half full, a bag zipped open on the bed).
  - light: the hour, where the light comes from, its colour. The same for a whole scene.
  - behind: where the camera stands in the layout, then what it sees behind the people and on which side of the picture, left to right. A camera on the other side of the room sees the furniture the other way round: work it out from the layout. A mirror shows its reflection.
  - action: the gesture in order, step by step, small enough for the length of the shot: which hand, what it really touches (the lever handle, never the lock), which way things move (the door opens towards us, hinges on the left), and how it ends.
  - change: `none` when everybody looks as they did when last seen; else `shown`, `ellipsis` or `story`, with `why` in {{ language }}.
- problems: what the script and the shots contradict by themselves and that this sheet cannot settle: something done twice, a garment put on that is already worn, a gesture that cannot fit in its shot, an ending nothing prepares. `said` in {{ language }} for the creator, `fix` in English. What you settled in the sheet is not a problem; an empty list is a good answer.
