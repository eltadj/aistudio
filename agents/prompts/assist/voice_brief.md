Write a voice design brief for {{ name }}, a {{ kind_label }}.

{% if profile %}
Profile:
{{ profile }}

{% endif %}
{% if notes %}
Notes from the creator:
{{ notes }}

{% endif %}
- description: in English, {{ description_chars[0] }} to {{ description_chars[1] }} characters, for a voice design model: age, gender or timbre, pitch, pace, accent, texture, attitude. Describe the sound, not the character's story.
- sample_text: a line this character would say, in {{ language_name }}, {{ sample_chars[0] }} to {{ sample_chars[1] }} characters, showing its personality.
