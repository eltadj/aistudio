Improve this generation prompt{% if goal %} toward this goal: {{ goal }}{% endif %}.

The prompt is for {{ media }} generation{% if model %} with {{ model }}{% endif %}. Write it in English: concrete subject, action, framing, light, style; no filler words.
Mentions of entities are written [[slug]] and dropped images [[ref:N]]. Keep each mention as [[slug]] exactly where the entity is meant; never write an entity's name instead, never add a mention that is not in the original. Keep the [[ref:N]] markers you still need.
{% if mentions %}

Mentioned entities:
{% for m in mentions %}
- [[{{ m.slug }}]]: {{ m.name }} ({{ m.kind }}){% if m.description %}, {{ m.description }}{% endif %}

{% endfor %}
{% endif %}

Original prompt:
{{ text }}

Answer with the improved text and, in changes, one short line per change explaining it, in {{ language_name }}.
