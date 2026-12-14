"""The offline preview and the app use one stimulus renderer and control contract."""
from pathlib import Path


def test_stimulus_surface(client):
    response = client.get("/stimulus?protocol=VEP_pattern_reversal&step=PR_0.25deg")
    assert response.status_code == 200
    preview = Path("preview/index.html").read_text(encoding="utf-8")
    template = Path("templates/stimulus.html").read_text(encoding="utf-8")
    panel = template.split("{% block content %}")[1].split("{% endblock %}")[0].strip()
    assert panel in preview
    for html in (response.text, preview):
        assert '<details class="card" id="meter" hidden>' in html
        assert 'id="stim-canvas"' in html
        assert 'id="readout"' not in html
        assert 'id="protocol"' in html
        assert html.index("iscev-pattern.js") < html.index("/js/stimulus.js")
        assert html.index("iscev-mf.js") < html.index("/js/stimulus.js")
