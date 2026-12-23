{% if references %}
Official references, the first {{ references | length }} picture(s), in this order:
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
Answer every question below, once each:
{% for q in questions %}
{{ q.number }}. {{ q.text }}
{% endfor %}
