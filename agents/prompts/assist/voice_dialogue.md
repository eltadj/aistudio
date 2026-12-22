Write a short exchange between two speakers, to hear their two voices one after the other.

{% for speaker in speakers %}
Speaker {{ loop.index }}: {{ speaker.name }}
{% if speaker.profile %}
{{ speaker.profile }}
{% endif %}

{% endfor %}
{% if notes %}
What it is about, from the creator:
{{ notes }}

{% endif %}
- lines: exactly {{ count }} lines, in {{ language_name }}, in the order they are said. speaker is 1 or 2; both speak, and they answer each other.
- text: only the words said, {{ line_chars[0] }} to {{ line_chars[1] }} characters. No name in front, no stage direction, no quotation marks. Each speaker keeps their own way of talking.
