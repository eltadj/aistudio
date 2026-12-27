Series: {{ series }}
Episode {{ number }}: {{ title }}
{% if logline %}
Pitch: {{ logline }}
{% endif %}
{% if cast %}
Characters seen: {{ cast | join(", ") }}
{% endif %}
Length: {{ seconds }} seconds
{% if beats %}

What happens, in order:
{% for beat in beats %}
- {{ beat }}
{% endfor %}
{% endif %}

Write one post for each of these networks:
{% for network in networks %}
- `{{ network.id }}` ({{ network.label }}): {% if network.title %}`title` of {{ network.title }} characters at most, `text` of {{ network.text }} at most{% else %}`title` left empty, `text` of {{ network.text }} characters at most{% endif %}; {% if network.tags %}`tags`: 4 to 8 words or short phrases, without #, no hashtag in the text{% else %}`tags` left empty, hashtags at the end of the text{% endif %}{% if network.forbidden %}; never the characters {{ network.forbidden }}{% endif %}

{% endfor %}
