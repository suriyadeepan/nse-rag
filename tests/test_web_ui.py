"""F08.3 static UI safety + Caddy routing invariants (no browser needed)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = (ROOT / "infra/ec2/ui.html").read_text()
TEMPLATE = (ROOT / "templates/template-01.html").read_text()
CADDYFILE = (ROOT / "infra/ec2/Caddyfile").read_text()


def test_ui_derived_from_template_with_api_adaptations():
    assert UI != TEMPLATE  # adapted copy, template preserved verbatim
    assert "question: query" in UI  # matches QueryRequest.question
    assert "data.references" in UI  # matches QueryResponse.references
    assert "entry.circular_id" in UI


def test_ui_never_persists_token_or_history():
    for forbidden in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
        assert forbidden not in UI, forbidden


def test_ui_token_only_in_memory_and_bearer_header():
    assert 'type="password"' in UI
    assert '"Authorization": "Bearer " + token' in UI
    # token never placed in URL/body: fetch target is bare same-origin path
    assert 'fetch("/api/query"' in UI


def test_ui_safe_rendering_no_inner_html():
    assert "innerHTML" not in UI
    assert "textContent" in UI


def test_ui_no_third_party_assets():
    # No externally loaded assets. Scheme literals for the runtime
    # source_url safety check (startsWith https://) are code, not assets.
    for forbidden in ('src="http', "src='http", 'href="http', "<script src", "<link", "@import", "url(http"):
        assert forbidden not in UI, forbidden


def test_ui_renders_source_url_as_safe_link():
    # F10.5 T008 demo bug: citations showed doc id/page but no source URL.
    assert "entry.source_url" in UI
    assert 'createEl("a", "passage-source-link"' in UI
    assert 'sourceLink.rel = "noopener noreferrer"' in UI
    assert 'sourceLink.target = "_blank"' in UI
    # only http(s) links allowed (blocks javascript:/data: hrefs)
    assert 'startsWith("https://")' in UI and 'startsWith("http://")' in UI


def test_ui_has_all_three_modes_and_recovers_form():
    for mode in ('value="dense"', 'value="hybrid"', 'value="hybrid-rerank"'):
        assert mode in UI
    assert "setFormDisabled(false)" in UI  # restored in finally


def test_caddyfile_ui_handle_precedes_proxy_and_8000_stays_loopback():
    assert "@ui path /ui /ui.html" in CADDYFILE
    assert CADDYFILE.index("@ui path") < CADDYFILE.index("reverse_proxy 127.0.0.1:8000")
    assert "127.0.0.1:8000" in CADDYFILE
    assert ":8000" not in CADDYFILE.replace("127.0.0.1:8000", "")
    # F08.2 safeguards preserved
    assert "default_sni 15.207.74.20" in CADDYFILE
    assert "profile shortlived" in CADDYFILE
    assert "request>headers>Authorization delete" in CADDYFILE
