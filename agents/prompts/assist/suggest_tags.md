Describe each of the {{ count }} images that come first in this message, in order: image 1 is index 1.
{% for item in items %}
{% if item.expected %}
Image {{ item.index }} was asked as: {{ item.expected }}.
{% endif %}
{% if item.tags %}
Image {{ item.index }} already has the tags: {{ item.tags | join(", ") }} (do not repeat them).
{% endif %}
{% endfor %}

For each image give its index, up to {{ max_tags }} tags, and what you can see of view_yaw, expression, pose, framing and lighting.
