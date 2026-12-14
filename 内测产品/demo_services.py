"""Small offline backend. Uses the project's routing hints and actual BM25 corpus."""
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace

from dialogue_state import topic_hint


class DemoServices:
    mode = "demo"
    state = "ready"

    def __init__(self, config, data):
        self.config = config
        rag = Path(config["rag_root"])
        for module_dir in (rag, Path(config["intent_model_root"]) / "manual_chat"):
            sys.path.insert(0, str(module_dir))
        from routing_policy import apply_routing, complaint_match, REFUSAL
        from search import Retriever

        self.route = apply_routing
        self.complaint_match = complaint_match
        self.refusal = REFUSAL
        self.bm25 = Retriever()
        self.assets = SimpleNamespace(chunks={r["chunk_id"]: r for r in self.bm25.rows})
        self.query_count = sum(len(r["queries"]) for r in self.bm25.rows)

    def close(self):
        pass

    def status(self):
        return dict(mode=self.mode, status=self.state, error=None,
                    intent_model="离线演示 · 规则路由", embedding_model=None,
                    query_count=self.query_count, chunk_count=len(self.assets.chunks),
                    knowledge_file=Path(self.config["knowledge_source"]).name,
                    knowledge_files=[Path(p).name for p in self.config["knowledge_sources"]],
                    bert_calls=0, vector_calls=0, rerank_calls=0, reranker=None)

    def predict(self, text):
        started = time.perf_counter()
        intent = topic_hint(text)
        if re.search(r"人工|真人|投诉|专员", text) and not self.refusal.search(text):
            intent = "transfer_human"
        elif intent is None:
            if re.search(r"无理由|能退|退吗|申请售后|想退|保修|换货", text):
                intent = "return_consult"
            elif re.search(r"到哪|送到|配送|运单|没到货", text):
                intent = "logistics"
            elif re.search(r"优惠|叠加|折扣|领券|价保", text):
                intent = "promo_1111"
        result = self.route(text, dict(mode=self.mode, intent=intent or "chitchat",
                                       confidence=None, top3=[]))
        if result["routing"]["source"] == "bert":
            result["routing"].update(source="demo_rules", reason="离线演示使用规则路由")
        result["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
        return result

    def rag(self, query, intent, state, threshold, activity_id=None, allow_general=False):
        started = time.perf_counter()
        rows = self.bm25.search(query, intent, 3, activity_id=activity_id,
                                allow_general=allow_general)
        hits = []
        for rank, row in enumerate(rows, 1):
            chunk = self.assets.chunks[row["chunk_id"]]
            hits.append(dict(parent_chunk_id=row["chunk_id"], text=row["text"],
                             answer_context=row["answer_context"], metadata=chunk["metadata"],
                             article_title=row["article_title"], article_number=row["article_number"],
                             source_file=row["source_file"], activity_id=row["activity_id"],
                             bm25_score=row["score_raw"], bm25_rank=rank, score=None))
        return dict(mode=self.mode, query=query, hits=hits, candidates=hits,
                    best_score=None, best_rerank_logit=None, candidate_count=len(hits),
                    passed=bool(hits), threshold=None, cache_mode="bm25",
                    version=self.bm25.fingerprint, reranker=None,
                    source=list(dict.fromkeys(h["source_file"] for h in hits)),
                    latency_ms=round((time.perf_counter()-started)*1000, 3))
