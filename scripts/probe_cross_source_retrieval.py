"""Experiment 3/3.1 (F10.4): cross-source vs same-source retrieval.

Exp 3:  docs embedded on PAIL (qwen3-embedding-8b-q4_k_m, native 4096 -> trunc768+L2),
        queries embedded on OpenCode Go (qwen3-embedding-8b, dimensions=768).
Exp 3.1: docs AND queries on OpenCode Go (768). Same texts, same questions.
Sample: stratified 100 of the 518 F10.3 content_keep docs (see journal).
Doc text protocol (both arms): extracted text, first 6000 chars.
"""
import json, math, os, sqlite3, subprocess, sys, tempfile, time
sys.path.insert(0, 'src')
from pathlib import Path
from nse_rag.content_filter import extract
from nse_rag.reg30_classifier import PailReg30Classifier

QUESTIONS = [
    ("What BESS supply order did Pace Digitek's subsidiary Lineage Power secure from G R Infraprojects, and for how much?", 0),
    ("Which joint venture agreement did Zydus terminate, and what stake did it acquire?", 1),
    ("How was Azad Engineering's supply agreement with GE Steam Power amended to extend to 2032, and what is the incremental value?", 2),
    ("What amalgamation or merger involving Larsen & Toubro was disclosed in December 2026?", 3),
    ("Which tax authorities passed orders against ACC Limited, and what will the company do about them?", 4),
    ("What action or order was passed against Sahajanand Medical Technologies by the Deputy Commissioner, Lucknow?", 5),
    ("At what rating did Crisil reaffirm Balajikrupa Projects Private Limited?", 6),
    ("What rating did Crisil assign to The Arasan Aluminium Industries' bank facilities?", 7),
    ("To what rating was Popular Wheelers India's rating migrated by Crisil?", 8),
    ("To what rating did Crisil downgrade Replika Packaging Private Limited?", 9),
    ("Why did India Ratings upgrade Raidurgam Developers' bank loan facilities to IND A+?", 10),
    ("Why did India Ratings withdraw the rating on KESHVI 02 2024's securities?", 11),
    ("At what ratings did India Ratings affirm Nhava Sheva Business Park's bank loan facilities?", 12),
    ("What rating did India Ratings assign to Shivababa Foods' bank loan facilities?", 13),
    ("How did Travelstack Tech's Q2 FY27 GTV, revenue from operations and Adjusted PAT grow versus last year?", 14),
    ("What were Swara Baby Products' Q2 FY27 revenue growth and operating cash flow highlights?", 15),
    ("What rating action did CARE take on IL&FS Financial Services' long-term bank facilities?", 16),
    ("What rating did CARE reaffirm and withdraw for POCL Enterprises Limited?", 17),
    ("What is the registered office and business of Shriram Food Industry Limited, which issued a red herring prospectus?", 18),
    ("What services did Orient Technologies present at its December 2026 analyst meet?", 19),
]

QUESTIONS_HARD = [
    ("Which filing reports a material subsidiary securing a Rs 367 crore battery energy storage supply Letter of Award from an infrastructure projects company?", 0),
    ("Which filing reports termination of a joint venture agreement and acquisition of the partner's stake by an Indian pharma company?", 1),
    ("Which filing reports a supply agreement amendment extended to 2032 for highly engineered airfoils, with incremental value of about USD 160 million?", 2),
    ("Which filing reports an amalgamation or merger scheme involving a large engineering conglomerate?", 3),
    ("Which filing reports state tax and GST demand orders against a cement company, which it will contest before the authorities?", 4),
    ("Which filing reports a demand order passed by a Deputy Commissioner in Lucknow against a medical technologies company?", 5),
    ("Which Crisil factsheet reaffirms a projects company's rating at 'Crisil BBB / Stable / Crisil A3+'?", 6),
    ("Which Crisil factsheet assigns 'Crisil BBB- / Stable / Crisil A3' to an aluminium manufacturer's bank facilities?", 7),
    ("Which Crisil factsheet shows a rating migrated to 'Crisil BB+/Stable'?", 8),
    ("Which Crisil factsheet shows a packaging company's rating downgraded to 'Crisil A/Stable'?", 9),
    ("Which India Ratings rationale upgrades a developer's bank loan facilities to 'IND A+' after changing from a linkage-based analytical approach?", 10),
    ("Which India Ratings rationale withdraws the rating on an asset-backed securitisation transaction originated by a finance company?", 11),
    ("Which India Ratings rationale affirms 'IND AA-/Stable/IND A1+' on a business park company's bank loan facilities?", 12),
    ("Which India Ratings rationale assigns 'IND A2' to a private food company's bank loan facilities?", 13),
    ("Which filing presents an FAQ on quarterly results with GTV, revenue from operations and Adjusted PAT growth for Q2 FY27?", 14),
    ("Which filing reports record Q2 revenue crossing Rs 400 crore, up 46% year on year, for a hygiene products manufacturer?", 15),
    ("Which CARE press release reaffirms a 'CARE D' rating on a financial services company's long-term bank facilities?", 16),
    ("Which CARE press release reaffirms 'CARE BBB+/Stable / CARE A2' and withdraws some facilities of an enterprises company?", 17),
    ("Which red herring prospectus is for a Nagpur-based food industry company?", 18),
    ("Which analyst meet presentation lists data centre solutions, cybersecurity and cloud services of an enterprise technology company?", 19),
]

GOLD_IDS = [g['doc_id'] for g in json.load(open('/tmp/exp3_gold_candidates.json'))]
OC_URL = "https://opencode.ai/inference/go/openai/v1/embeddings"
OC_MODEL = "qwen3-embedding-8b"
PRICE_PER_TOKEN = 0.01 / 1_000_000


def l2norm(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


def oc_embed(texts, dims=768):
    body = json.dumps({"model": OC_MODEL, "input": texts, "dimensions": dims, "encoding_format": "float"})
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as tf:
        tf.write(body); path = tf.name
    try:
        r = subprocess.run(["curl", "-sS", "-m", "180", "-H", "Authorization: Bearer " + os.environ['OPENCODE_API_KEY'],
                            "-H", "Content-Type: application/json", "--data-binary", "@" + path, OC_URL],
                           capture_output=True, text=True, timeout=200)
    finally:
        os.unlink(path)
    d = json.loads(r.stdout)
    vecs = [x['embedding'] for x in sorted(d['data'], key=lambda x: x['index'])]
    return vecs, d.get('usage') or {}


def pail_embed(texts):
    p = PailReg30Classifier(timeout=900)
    out = []
    for i in range(0, len(texts), 8):
        batch = texts[i:i + 8]
        raw = p.call_tool("embed_texts", {"texts": batch, "model": "qwen3-embedding-8b-q4_k_m"})
        parsed = json.loads(raw)
        vecs = parsed.get('vectors') or parsed.get('embeddings') or parsed.get('data')
        if vecs and isinstance(vecs[0], dict):
            vecs = [v['embedding'] for v in vecs]
        out.extend([float(x) for x in v] for v in vecs)
        print(f'pail batch {i//8+1}: {len(out)}/{len(texts)}', flush=True)
    return out


def rank_of(qvec, doc_vecs, gold_idx):
    sims = []
    for j, dv in enumerate(doc_vecs):
        s = sum(a * b for a, b in zip(qvec, dv))
        sims.append((s, j))
    sims.sort(reverse=True)
    for rank, (_, j) in enumerate(sims, start=1):
        if j == gold_idx:
            return rank
    return None


def metrics(ranks):
    return {
        'recall_at_1': sum(1 for r in ranks if r == 1) / len(ranks),
        'recall_at_5': sum(1 for r in ranks if r <= 5) / len(ranks),
        'recall_at_10': sum(1 for r in ranks if r <= 10) / len(ranks),
        'mrr': sum(1 / r for r in ranks) / len(ranks),
        'ranks': ranks,
    }


def main():
    sample_ids = json.load(open('/tmp/exp3_sample_ids.json'))
    con = sqlite3.connect('file:data/index/manifest.sqlite3?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    texts, ids = [], []
    for doc_id in sample_ids:
        r = con.execute("SELECT local_path, raw_meta_json FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        rm = json.loads(r['raw_meta_json'] or '{}')
        kind = ((rm.get('f103') or {}).get('kind')) or 'pdf'
        ex = extract(Path(r['local_path']), kind)
        texts.append(' '.join(ex.text.split())[:6000])
        ids.append(doc_id)
    gold_idx = [ids.index(GOLD_IDS[g]) for _, g in QUESTIONS]
    questions = [q for q, _ in QUESTIONS]
    total_tokens = 0
    t0 = time.time()
    pail_vecs = [l2norm(v[:768]) for v in pail_embed(texts)]
    print(f'PAIL done {time.time()-t0:.0f}s', flush=True)
    oc_doc_vecs = []
    for i in range(0, len(texts), 16):
        vecs, usage = oc_embed(texts[i:i + 16])
        total_tokens += usage.get('total_tokens', 0)
        oc_doc_vecs.extend(vecs)
    print(f'OpenCode docs done, tokens={total_tokens}', flush=True)
    q_vecs, qu = oc_embed(questions)
    total_tokens += qu.get('total_tokens', 0)
    r_cross = [rank_of(qv, pail_vecs, gi) for qv, gi in zip(q_vecs, gold_idx)]
    r_same = [rank_of(qv, oc_doc_vecs, gi) for qv, gi in zip(q_vecs, gold_idx)]
    hard_qs = [q for q, _ in QUESTIONS_HARD]
    hard_gold = [ids.index(GOLD_IDS[g]) for _, g in QUESTIONS_HARD]
    hard_qvecs, hu = oc_embed(hard_qs)
    total_tokens += hu.get('total_tokens', 0)
    hard_cross = [rank_of(qv, pail_vecs, gi) for qv, gi in zip(hard_qvecs, hard_gold)]
    hard_same = [rank_of(qv, oc_doc_vecs, gi) for qv, gi in zip(hard_qvecs, hard_gold)]
    m_cross, m_same = metrics(r_cross), metrics(r_same)
    def deg(a, b):
        return round((b - a) / b * 100, 2) if b else None
    res = {
        'n_docs': len(ids), 'n_questions': len(questions),
        'exp3_cross_source_pail_docs_opencode_queries': m_cross,
        'exp31_same_source_opencode': m_same,
        'degradation_pct_exp3_vs_exp31': {
            'recall_at_1': deg(m_cross['recall_at_1'], m_same['recall_at_1']),
            'recall_at_5': deg(m_cross['recall_at_5'], m_same['recall_at_5']),
            'recall_at_10': deg(m_cross['recall_at_10'], m_same['recall_at_10']),
            'mrr': deg(m_cross['mrr'], m_same['mrr']),
        },
        'hard_namefree_questions_exp3_cross': metrics(hard_cross),
        'hard_namefree_questions_exp31_same': metrics(hard_same),
        'opencode_tokens': total_tokens,
        'opencode_list_cost_usd': total_tokens * PRICE_PER_TOKEN,
    }
    json.dump(res, open('/tmp/exp3_results.json', 'w'), indent=1)
    print(json.dumps(res, indent=1), flush=True)


if __name__ == '__main__':
    main()
