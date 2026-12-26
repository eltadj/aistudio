Check the storyboard of episode {{ story.episode_number }}, "{{ story.title }}", before anything is filmed: {{ story.logline }}

{% if pictures %}
Official images, in this order:
{% for p in pictures %}
- picture {{ loop.index }}: {{ p }}
{% endfor %}

{% endif %}
Then the {{ shots | length }} image(s) of the storyboard, one per shot, in the order of the film. Each one is the very first instant of its shot.

What must stay the same, as the sheet says it:
{{ sheet }}

The shots:
{% for s in shots %}
[{{ s.id }}] scene {{ s.scene }}, {{ s.place }}, {{ s.camera }}: {{ s.description }}{% if s.people %} On screen: {{ s.people | join(", ") }}.{% endif %}

{% endfor %}
{% if fresh %}

Most of these images were compared before. New, or no longer after the same shot: {{ fresh | join(", ") }}. Compare those with all the others.
{% endif %}
{% if known %}

Already said to the creator, and still true. Do not say it again:
{% for k in known %}
- {{ k }}
{% endfor %}
{% endif %}
{% if meant %}

The creator says this is meant to be so. Never bring it up again:
{% for m in meant %}
- {{ m }}
{% endfor %}
{% endif %}

First `shots`, one entry per shot, in the same order: what each image really shows. Look at the image, not at the sheet: writing what should be there is the one way to miss a mistake.
- people: everybody on screen, with the same slugs. For each: `face` (its shape, the size and colour of the eyes, the apparent age), `clothes` (every garment and its state: open, buttoned, tucked in), `shoes` (bare feet are worth saying), `hair` (parting, length, tied or loose), `jewellery` (each piece and the side it is on), `hands` (what each one holds or touches). Write "not visible" for what is out of the frame, hidden or too small.
- furniture: each big piece, door, window, mirror and picture you see, and whether it is on the left, in the middle or on the right of the image, near or far.
- light: where it comes from, its colour, the hour it looks like.
- gesture: what the person is doing at that instant.

Then `problems`: what does not follow. Read your own entries one against the other, for the whole episode and not only from one shot to the next:
- the same person in every shot where they appear, side by side: face, age, hair, build. A raised fringe or another expression is not another face.
- clothes, shoes and jewellery from head to toe. They change only where the sheet says so.
- each place: a camera that did not cross the room sees the furniture on the same side; one on the other side sees it reversed. Say it when two images of the same place cannot be the same room.
- what hands hold and where objects are, from the end of a shot to the opening of the next.
- the light inside a scene, and the hour it looks like against the hour of the story.
- what is already done when the shot opens: a shirt already buttoned before the shot that buttons it.
- a mistake of drawing anybody would see: a hand with six fingers, a head cut by the frame, somebody drawn twice, an object going through another.
For each one:
- shots: all those it is about. `redo`: the one to draw again, the one that is wrong and not the one that is right; "" when it is the script or the shot list that must change.
- verdict: `contradiction` when you can point at it in the images; `uncertain` when it is hidden, blurred or too small to tell. Never turn a doubt into a contradiction.
- severity: `high` when a viewer notices it without looking for it, `medium` when they might, `low` for a detail.
- said: in {{ language }}, one or two short sentences for the creator: what is seen in which shot, and what was expected.
- fix: in {{ language }}, what to ask of whoever draws `redo` again, concretely: what to show and where, never what to avoid only.
What is out of the frame, behind somebody, reflected in a mirror, or declared by the sheet as a change is not a problem. An empty list is a good answer: do not look for something to say.
