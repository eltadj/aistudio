{% if task.intent %}
What the creator wants for episode {{ task.number }}:
"""
{{ task.intent }}
"""
{% endif %}
{% if current %}

The script as it is, "{{ current.title }}": {{ current.logline }}
{% for beat in current.beats %}

[{{ beat.id }}] scene {{ beat.scene }}, {{ beat.location }}, {{ beat.time_of_day }}{% if beat.weather %}, {{ beat.weather }}{% endif %} ({{ beat.purpose }})
{{ beat.summary }}
Cast: {{ beat.cast | join(", ") or "nobody" }}
{% for line in beat.lines %}
- line {{ line.id }}, {{ line.speaker }}{% if line.delivery %} ({{ line.delivery }}){% endif %}: "{{ line.text }}"
{% endfor %}
{% for change in beat.changes %}
- changes {{ change }}
{% endfor %}
{% endfor %}
{% endif %}
{% if task.board %}

The shots made from it:
{% for shot in task.board %}
- shot {{ shot.number }} [{{ shot.beat }}], {{ shot.framing }}, {{ shot.seconds }} s: {{ shot.description }} (image {{ shot.image }}{% if shot.clip %}, clip {{ shot.clip }}{% endif %})
{% endfor %}
{% endif %}
{% if task.on_screen %}

On the creator's screen now: shot {{ task.on_screen | join(", shot ") }}{% if task.images %}, its image attached{% endif %}. "This shot", "this image" mean it.
{% endif %}
{% if task.history %}

The conversation so far:
{% for said in task.history %}
{{ said.role }}: {{ said.text }}
{% endfor %}
{% endif %}
{% if task.message %}

What the creator says now:
"""
{{ task.message }}
"""
{% endif %}
{% if asked %}

What you looked up:
{% for look in asked %}
> {{ look.tool }}({{ look.argument }})
{{ look.answer }}
{% endfor %}
{% endif %}
{% if feedback %}

The script you handed in breaks rules of the canon:
{% for line in feedback %}
- {{ line }}
{% endfor %}
Hand it in again with this fixed. Only if the creator explicitly asked for it, keep it and add a rule_exception change naming the rule.
{% endif %}

{% if task.write %}
Write the script.
{% else %}
Answer the creator. Hand in a script only if they ask for one or for a change to it; then change what they ask and keep the rest word for word, ids included.
{% endif %}
{% if last %}
You cannot look anything up any more: answer now.
{% endif %}
