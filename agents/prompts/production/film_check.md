Watch episode {{ story.episode_number }}, "{{ story.title }}", once more before it is published: {{ story.logline }}

{% if pictures %}
Official images, in this order:
{% for p in pictures %}
- picture {{ loop.index }}: {{ p }}
{% endfor %}

{% endif %}
Then {{ count }} images of the finished film, in its order: for each shot its first instant, its last one, and some between. Their number starts again at 1.
{% if sheet %}

What must stay the same, as the sheet says it:
{{ sheet }}
{% endif %}

The shots:
{% for s in shots %}
[{{ s.id }}] scene {{ s.scene }}, {{ s.place }}, {{ s.camera }}; images {{ s.images }}: {{ s.description }}{% for l in s.lines %} {{ l.speaker }} says: "{{ l.text }}"{% endfor %}{% if s.people %} On screen: {{ s.people | join(", ") }}.{% endif %}

{% endfor %}
{% if sound %}

What was measured of its sound:
{% for x in sound %}
- {{ x }}
{% endfor %}
{% endif %}
{% if fresh %}

Most of these shots were watched before. New, or no longer after the same shot: {{ fresh | join(", ") }}. Compare those with all the others.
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

First `shots`, one entry per shot{% if fresh %} listed as new{% endif %}, in the same order: what its images really show. Look at the images, not at the sheet: writing what should be there is the one way to miss a mistake.
- people: everybody on screen, with the same slugs. For each: `face` (its shape, the size and colour of the eyes, the apparent age), `clothes` (every garment and its state: open, buttoned, how long and how wide, which side the slit is on), `shoes` (bare feet are worth saying), `hair` (parting, length, tied or loose), `jewellery` (each piece and the side it is on), `hands` (what each one holds or touches, from the first image to the last). Write "not visible" for what is out of the frame, hidden or too small.
- furniture: each big piece, door, window, mirror and picture you see, and whether it is on the left, in the middle or on the right of the image, near or far.
- light: where it comes from, its colour, the hour it looks like.
- gesture: what is done, step by step, from the first image to the last, with what each hand really touches.

Then `viewer`, in {{ language }}, three sentences at most: what somebody who has read none of this understands of the story, what surprises them, and what they still ask themselves at the last image.

Then `problems`: what does not follow. Read your own entries one against the other, for the whole film and not only from one shot to the next:
- the same person in every shot where they appear, side by side: face, apparent age, eyes, hair, build. A raised fringe, another expression or a reflection is not another face.
- clothes, shoes and jewellery from head to toe. They change only where the film shows it or the sheet says so. In a mirror, left and right are reversed: allow for it.
- each place: a camera that did not cross the room sees the furniture on the same side; one on the other side sees it reversed. Say it when two shots of the same place cannot be the same room.
- where one shot ends and the next one opens: hands, objects, position, what was already done.
- the story told by the gestures: something done twice, something hard to do that was already done, a gesture that touches the wrong thing or goes the wrong way.
- the light inside a scene, and the hour it looks like against the hour of the story.
- a mistake of drawing anybody would see: a hand with six fingers, a head cut by the frame, somebody drawn twice, an object going through another, something that appears or vanishes.
- the rhythm (topic `rhythm`): the same gesture or the same camera move again and again, a shot that adds nothing, an ending that does not end. The sound (topic `sound`): only what was measured. These are matters of taste: `low` or `medium`, never more.
For each one:
- shots: all those it is about. `redo`: the one to film again, the one that is wrong and not the one that is right; "" when it is the script or the shot list that must change.
- image: the number of the image of the film that shows it best, 0 when none does.
- verdict: `contradiction` when you can point at it in the images; `uncertain` when it is hidden, blurred or too small to tell. Never turn a doubt into a contradiction.
- severity: `high` when a viewer notices it without looking for it, `medium` when they might, `low` for a detail.
- said: in {{ language }}, one or two short sentences for the creator: what is seen in which shot, and what was expected.
- fix: in {{ language }}, what to ask of whoever films `redo` again, concretely: what to show and where, never what to avoid only.
What is out of the frame, behind somebody, or declared by the sheet as a change is not a problem. An empty list is a good answer: do not look for something to say.
