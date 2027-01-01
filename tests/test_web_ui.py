"""UI tests: /ui page from templates/rag-ui-template.html (no browser needed)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = (ROOT / "infra/ec2/ui.html").read_text()
TEMPLATE = (ROOT / "templates/rag-ui-template.html").read_text()
CADDYFILE = (ROOT / "infra/ec2/Caddyfile").read_text()


def test_ui_looks_exactly_like_template():
    # Same CSS byte-for-byte except the marked ui.html-only source-link
    # block; only JS wiring + chips/token text adapted otherwise.
    def css(text):
        return text[text.find("<style>"):text.find("</style>")]

    import re

    ui_css = re.sub(r"\n    /\* SOURCE LINK.*?    /\* END SOURCE LINK \*/\n", "", css(UI), flags=re.DOTALL)
    assert ui_css == css(TEMPLATE)
    assert UI != TEMPLATE  # adapted copy, template preserved verbatim


def test_ui_source_link_is_ghost_pill_with_icon():
    assert ".passage-source-link:visited" in UI  # never purple/underlined
    assert "text-decoration: none" in UI
    assert "display: inline-flex" in UI
    assert "margin-top: 10px" in UI
    assert ".passage-source-link:hover" in UI
    assert ".passage-source-link:focus-visible" in UI
    assert "createElementNS('http://www.w3.org/2000/svg', 'svg')" in UI
    assert "src.rel = 'noopener noreferrer'" in UI
    assert "src.target = '_blank'" in UI


def test_ui_has_sample_response():
    assert "Load Sample Response" in UI
    assert "const SAMPLE_RESPONSE" in UI
    assert "Sample Preview" in UI


def test_ui_try_chips_are_real_questions():
    # Verified against the cloud (eval/f106-demo-questions.md), not filler.
    assert "Mastek Limited about Action(s) taken or orders passed" in UI
    assert "AU Small Finance Bank Limited about Credit Rating" in UI
    assert "Summarize Q3 FY26 revenue guidance" not in UI


def test_ui_remembers_token_but_always_shows_field():
    assert "localStorage.setItem(TOKEN_KEY" in UI
    assert "localStorage.getItem(TOKEN_KEY)" in UI
    assert "setTokenRowVisible(false)" not in UI  # field always visible/editable
    assert "setTokenRowVisible(true)" in UI
    assert "effectiveToken()" in UI  # submit always reads the visible field
    assert "Token Saved" in UI
    assert "document.cookie" not in UI  # never in a cookie


def test_ui_matches_real_api_shape():
    assert "question: query" in UI  # QueryRequest.question
    assert "data.references" in UI  # QueryResponse.references -> passages
    assert "entry.circular_id" not in UI  # old page field names are gone
    assert "Authorization': `Bearer ${effectiveToken()}`" in UI
    assert 'fetch(\'/api/query\'' in UI or 'fetch("/api/query"' in UI


def test_ui_safe_rendering_and_source_links():
    # innerHTML only in a comment; API data rendered via textContent.
    assert UI.count("innerHTML") == UI.count("Never uses innerHTML")
    assert "Open source document" in UI
    assert 'src.rel = \'noopener noreferrer\'' in UI or 'src.rel = "noopener noreferrer"' in UI
    assert 'src.startsWith("https://")' in UI or "p.source_url.startsWith('https://')" in UI


def test_ui_no_third_party_assets():
    for forbidden in ('src="http', "src='http", "<script src", "<link", "@import", "url(http"):
        assert forbidden not in UI, forbidden


def test_ui_has_all_three_modes():
    for mode in ('data-mode="dense"', 'data-mode="hybrid"', 'data-mode="hybrid-rerank"'):
        assert mode in UI


def test_fastapi_serves_ui_without_token():
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from nse_rag.api import create_app

    app = create_app(indexes=SimpleNamespace(node_count=1),
                     open_indexes=lambda _p: SimpleNamespace(node_count=1))
    with TestClient(app, raise_server_exceptions=False) as client:
        page = client.get("/ui")  # public shell; token lives in browser
        assert page.status_code == 200
        assert "Load Sample Response" in page.text


def test_caddyfile_ui_handle_precedes_proxy_and_8000_stays_loopback():
    assert "@ui path /ui /ui.html" in CADDYFILE
    assert CADDYFILE.index("@ui path") < CADDYFILE.index("reverse_proxy 127.0.0.1:8000")
    assert "127.0.0.1:8000" in CADDYFILE
    assert ":8000" not in CADDYFILE.replace("127.0.0.1:8000", "")
    assert "default_sni 15.207.74.20" in CADDYFILE
    assert "profile shortlived" in CADDYFILE
    assert "request>headers>Authorization delete" in CADDYFILE
