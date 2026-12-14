"""Rebuild the two local demo corpora and BM25 index using only Python's stdlib.

No network requests. Vector embeddings, Qdrant and the reranker are optional
and must be prepared separately. See README.md in this directory.
"""
import hashlib
import json
from pathlib import Path
import sys

KB = Path(__file__).resolve().parent
RAG = KB / "RAG工程"


def read_template(directory, name="config"):
    return json.loads((directory / (name + ".template.json")).read_text("utf-8"))


def local_path(root, value):
    result = (root / value).resolve()
    if root not in result.parents:
        raise ValueError(f"Path outside the knowledge base: {value!r}")
    return result


def save_config(path, config):
    data = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)
    return path


def configure_index():
    """Resolve vector-stage templates without importing any optional packages."""
    embed = RAG / "向量化"
    db = RAG / "向量数据库"
    ec = read_template(embed, "embedding_config")
    for key in ("queries_path", "chunks_path", "smoke_cases_path"):
        ec[key] = str(local_path(RAG, ec[key]))
    if ec["input_normalization"]["code_sha256"] != hashlib.sha256(
        (RAG / "activity_normalization.py").read_bytes()
    ).hexdigest():
        raise ValueError("Normalization changed. Check line endings and review its manifest.")
    save_config(embed / "embedding_config.json", ec)
    dc = read_template(db, "database_config")
    dc["embedding_directory"] = str(local_path(RAG, dc["embedding_directory"]))
    save_config(db / "database_config.json", dc)
    return ec["expected_query_count"], dc["expected_vectors"]


def build():
    if not __debug__:
        raise RuntimeError("Run without -O. Corpus validation requires Python assertions.")
    sys.path.insert(0, str(RAG))
    import rag_pipeline
    from search import Retriever

    config = read_template(RAG)
    config["source_path"] = str(local_path(KB, config["source_path"]))
    for entry in config["datasets"]:
        directory = local_path(RAG, entry["dataset_directory"])
        entry["source_path"] = str(local_path(KB, entry["source_path"]))
        child = read_template(directory)
        child["source_path"] = str(local_path(KB, child["source_path"]))
        if child["source_path"] != entry["source_path"] or child["document_id"] != entry["document_id"]:
            raise ValueError(f"Mismatched source configuration for {entry['document_id']}")
        rag_pipeline.build(
            save_config(directory / "config.json", child),
            directory / "data",
            directory / "enrichments.llm.jsonl",
        )
    manifest = rag_pipeline.build(save_config(RAG / "config.json", config))
    expected_queries, expected_vectors = configure_index()
    if not (manifest["synthetic_queries"] == expected_queries == expected_vectors):
        raise ValueError("Query counts changed. Review embedding and vector DB templates.")
    index = Retriever()
    if len(index.rows) != manifest["chunks"]:
        raise ValueError("Published data does not match the build manifest.")
    return {name: manifest[name] for name in ("documents", "chunks", "synthetic_queries")}


if __name__ == "__main__":
    print(json.dumps(build()))
