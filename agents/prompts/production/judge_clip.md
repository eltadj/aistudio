{% if references %}
Pictures to compare with, the first {{ references | length }}, in this order:
{% for r in references %}
- picture {{ loop.index }}: {{ r }}
{% endfor %}
{% endif %}
Then {{ frames | length }} images of the clip, in order. In your answers, `images` holds their numbers below, from 1:
{% for f in frames %}
- image {{ loop.index }}: shot {{ f.shot }}, at {{ f.at_s }} s
{% endfor %}

What the clip should show:
{% for s in shots %}
- Shot {{ loop.index }} ({{ s.framing }}, {{ s.seconds }} s, in {{ s.place }}): {{ s.description }}{% if s.people %} On screen: {{ s.people | join(", ") }}.{% endif %}

{% endfor %}
First `watched`, one line per image, in order: what is really there, not what should be. Say what each hand touches or holds, what everybody has on down to the shoes, which objects and furniture are there and on which side of the picture. Write "not visible" for what is hidden or out of the frame.

Then read your own lines one against the other, and answer every question below, once each:
{% for q in questions %}
{{ q.number }}. {{ q.text }}
{% endfor %}
