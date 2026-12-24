import hashlib
from types import SimpleNamespace

from fastapi.testclient import TestClient

from nse_rag.api import create_app

TEST_KEY = "test-key"
TEST_DIGEST = hashlib.sha256(TEST_KEY.encode()).hexdigest()
AUTH = {"Authorization": "Bearer " + TEST_KEY}


def _fake_app(captured, *, insufficient=False):
    ref = SimpleNamespace(source_id="S1", circular_id="NSE/CMTR/4", title="Trading Hours", date="2026-01-01", page_number=3, passage="Trading hours are extended.")
    answer = SimpleNamespace(
        answer="Insufficient evidence in the retrieved passages to answer this question." if insufficient else "Trading hours are extended [S1].",
        insufficient_evidence=insufficient,
        references=[ref],
        claims=[SimpleNamespace(claim="Trading hours are extended.", status=SimpleNamespace(value="Supported"), references=[ref])],
        validation_note="aid, not a guarantee",
    )

    def fake_retrieve(question, indexes, *, mode, settings):
        captured.update(question=question, indexes=indexes, mode=mode, candidate_top_k=settings.candidate_top_k, top_k=settings.top_k)
        return ["passage"]

    def fake_answer(question, passages):
        captured["answer_question"] = question
        captured["passages"] = passages
        return answer

    return create_app(indexes=SimpleNamespace(node_count=36853), retrieve_fn=fake_retrieve, answer_fn=fake_answer, api_key_sha256=TEST_DIGEST)


def test_query_defaults_to_hybrid_and_returns_citations_and_claims():
    captured = {}
    with TestClient(_fake_app(captured), headers=AUTH) as client:
        resp = client.post("/api/query", json={"question": "What changed?"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert captured["mode"] == "hybrid"
    assert captured["candidate_top_k"] == 30 and captured["top_k"] == 5
    assert body["references"][0]["circular_id"] == "NSE/CMTR/4"
    assert body["references"][0]["page_number"] == 3
    assert body["claims"][0]["status"] == "Supported"
    assert body["insufficient_evidence"] is False


def test_query_passes_mode_through_and_preserves_insufficient_evidence():
    captured = {}
    with TestClient(_fake_app(captured, insufficient=True), headers=AUTH) as client:
        resp = client.post("/api/query", json={"question": "Unknown thing?", "mode": "hybrid-rerank", "candidate_top_k": 12, "top_k": 3})
    assert resp.status_code == 200
    assert captured["mode"] == "hybrid-rerank"
    assert captured["candidate_top_k"] == 12 and captured["top_k"] == 3
    assert resp.json()["insufficient_evidence"] is True


def test_query_validation_rejects_empty_question_and_bad_mode():
    with TestClient(_fake_app({}), headers=AUTH) as client:
        assert client.post("/api/query", json={"question": "  "}).status_code == 422
        assert client.post("/api/query", json={"question": "x?", "mode": "bogus"}).status_code == 422


def test_health_and_ui():
    with TestClient(_fake_app({}), headers=AUTH) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "node_count": 36853}
        page = client.get("/")
        assert page.status_code == 200
        assert "hybrid-rerank" in page.text and "Citation" not in page.text  # mode select present
        # regression: insufficient-evidence banner must not duplicate the answer text
        assert "Insufficient evidence in the retrieved passages.</b>" not in page.text


def test_health_fails_closed_when_indexes_unavailable():
    def boom(_path):
        raise FileNotFoundError("missing index")

    app = create_app(open_indexes=boom, api_key_sha256=TEST_DIGEST)
    with TestClient(app, raise_server_exceptions=False, headers=AUTH) as client:
        assert client.get("/health").status_code == 503
        assert client.post("/api/query", json={"question": "x?"}).status_code == 503


def test_query_and_root_require_valid_bearer_key():
    with TestClient(_fake_app({})) as client:
        assert client.post("/api/query", json={"question": "What changed?"}).status_code == 401
        assert client.post("/api/query", json={"question": "What changed?"}, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/api/query", json={"question": "What changed?"}, headers={"Authorization": "Basic abc"}).status_code == 401
        assert client.get("/").status_code == 401
        assert client.get("/", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/", headers=AUTH).status_code == 200
        # health stays unauthenticated
        assert client.get("/health").status_code == 200


def test_unset_digest_fails_closed():
    app = create_app(indexes=SimpleNamespace(node_count=1), retrieve_fn=lambda *a, **k: [], answer_fn=lambda *a: None, api_key_sha256="")
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/api/query", json={"question": "x?"}, headers=AUTH).status_code == 401
        assert client.get("/", headers=AUTH).status_code == 401
