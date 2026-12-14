"""Publish a validated multi-document corpus without renumbering source records."""
import json,hashlib
from collections import Counter
from datetime import datetime,timezone,timedelta
from pathlib import Path


def rows(path):return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write_rows(path,values):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in values),encoding='utf-8')
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def load_documents(config_path):
    from rag_pipeline import validate_response,query_count_for,normalize
    path=Path(config_path).resolve();cfg=json.loads(path.read_text(encoding='utf-8'))
    documents=[];seen=set();chunk_ids=set();query_ids=set();questions=set()
    for entry in cfg['datasets']:
        docid=entry['document_id'];assert docid not in seen,'Duplicate document ID';seen.add(docid)
        folder=Path(entry['dataset_directory'])
        if not folder.is_absolute():folder=path.parent/folder
        dc=json.loads((folder/'config.json').read_text(encoding='utf-8'))
        assert dc['document_id']==docid and Path(dc['source_path']).resolve()==Path(entry['source_path']).resolve()
        source=Path(dc['source_path']);source_hash=sha(source)
        enriched=rows(folder/'data'/'chunks.enriched.jsonl');queries=rows(folder/'data'/'queries.jsonl')
        raw=rows(folder/'data'/'chunks.raw.jsonl');inputs=rows(folder/'data'/'embedding_records.jsonl')
        responses=rows(folder/'enrichments.llm.jsonl');answers={r['chunk_id']:r for r in responses}
        assert (folder/'data'/'source_snapshot.md').read_bytes()==source.read_bytes(),'Source changed; rebuild and enrich '+docid
        parents={r['chunk_id']:r for r in enriched}
        assert len(parents)==len(enriched) and set(parents)=={r['chunk_id'] for r in raw}
        for c in enriched:
            assert c['metadata']['document_id']==docid and c['metadata']['source_sha256']==source_hash
            assert c['chunk_id'] not in chunk_ids,'Cross-document chunk collision';chunk_ids.add(c['chunk_id'])
            validate_response(c,answers[c['chunk_id']],query_count_for(c,dc))
            assert c['queries']==answers[c['chunk_id']]['queries']
        for q in queries:
            parent=parents[q['parent_chunk_id']]
            assert q['query'] in parent['queries'] and q['intent_modules']==parent['metadata']['intent_modules']
            assert q['query_id'] not in query_ids,'Query ID collision';query_ids.add(q['query_id'])
            key=normalize(q['query']);assert key not in questions,'Normalized query collision';questions.add(key)
        assert len(queries)==sum(len(c['queries']) for c in enriched)
        assert len(inputs)==len(enriched)+len(queries) and all(r['parent_chunk_id'] in parents for r in inputs)
        documents.append(dict(document_id=docid,path=str(source.resolve()),sha256=source_hash,
            folder=folder,config=dc,raw=raw,chunks=enriched,queries=queries,inputs=inputs,responses=responses,
            tasks=rows(folder/'data'/'llm_tasks.jsonl')))
    return cfg,documents


def write_split(out,cfg,documents):
    out.mkdir(parents=True,exist_ok=True);snapshots=out/'source_snapshots';snapshots.mkdir(exist_ok=True)
    all_raw=[r for d in documents for r in d['raw']]
    write_rows(out/'chunks.raw.jsonl',all_raw)
    write_rows(out/'llm_tasks.jsonl',[r for d in documents for r in d['tasks']])
    for d in documents:(snapshots/(d['document_id']+'.md')).write_bytes(Path(d['path']).read_bytes())
    # Kept as the primary-book snapshot for legacy tools; sources are authoritative.
    (out/'source_snapshot.md').write_bytes(Path(documents[0]['path']).read_bytes())
    source_paths=[{k:d[k] for k in ['path','sha256','document_id']} for d in documents]
    dump(out/'split_manifest.json',dict(config=cfg,sources=source_paths,documents=len(documents),
        chunks=len(all_raw),articles=len({(r['metadata']['document_id'],r['metadata']['article_number']) for r in all_raw}),
        min_chunk_chars=min(len(r['text']) for r in all_raw),max_chunk_chars=max(len(r['text']) for r in all_raw),
        split_algorithm='Per-document Markdown structural recursion + Chinese recursive character splitting',
        separators=cfg['separators'],overlap_applies='within the same source article only',source_modified_by_pipeline=False))
    return source_paths


def split_merged(config_path,output=None):
    cfg,documents=load_documents(config_path);out=Path(output or Path(config_path).resolve().parent/'data')
    write_split(out,cfg,documents)
    return [r for d in documents for r in d['raw']]


def build_merged(config_path,output=None):
    from rag_pipeline import LABELS
    cfg,documents=load_documents(config_path);root=Path(config_path).resolve().parent
    out=Path(output or root/'data');source_paths=write_split(out,cfg,documents)
    chunks=[r for d in documents for r in d['chunks']];queries=[r for d in documents for r in d['queries']]
    inputs=[r for d in documents for r in d['inputs']]
    write_rows(out/'chunks.enriched.jsonl',chunks);dump(out/'chunks.enriched.json',chunks)
    write_rows(out/'queries.jsonl',queries);write_rows(out/'embedding_records.jsonl',inputs)
    write_rows(root/'enrichments.llm.jsonl',[r for d in documents for r in d['responses']])
    for intent in LABELS:write_rows(out/'by_intent'/(intent+'.jsonl'),[r for r in chunks if intent in r['metadata']['intent_modules']])
    review=['# 多文档Chunk与意图检查表','','| 文档 | 活动 | 条款 | chunk ID | 主意图 | 意图模块 | query数 |','|---|---|---|---|---|---|---:|']
    for c in chunks:
        m=c['metadata'];review.append(f'| {m["source_file"]} | {m.get("activity_id","通用")} | 第{m["article_number"]}条 {m["article_title"]} | {c["chunk_id"]} | {m["primary_intent"] or m["module_scope"]} | '+', '.join(m['intent_modules'])+f' | {len(c["queries"])} |')
    (out/'chunk_review.md').write_text('\n'.join(review)+'\n',encoding='utf-8')
    source_set=hashlib.sha256(json.dumps(source_paths,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    manifest=dict(built_at=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
        dataset_mode='multi_document',source_path=source_paths[0]['path'],source_sha256=source_paths[0]['sha256'],
        sources=source_paths,source_set_sha256=source_set,documents=len(documents),chunks=len(chunks),
        articles=len({(r['metadata']['document_id'],r['metadata']['article_number']) for r in chunks}),
        synthetic_queries=len(queries),embedding_records=len(inputs),
        primary_intent_counts=dict(Counter(r['metadata']['primary_intent'] or r['metadata']['module_scope'] for r in chunks)),
        searchable_module_counts=dict(Counter(m for r in chunks for m in r['metadata']['intent_modules'])),
        review_flags=[{'chunk_id':r['chunk_id'],'flags':r['metadata']['review_flags']} for r in chunks if r['metadata']['review_flags']],
        llm_response_sha256=sha(root/'enrichments.llm.jsonl'),split_config=cfg,
        embedding_status='not_run_for_this_merged_version',vector_database_status='not_created_for_this_merged_version',
        source_modified_by_pipeline=False,original_record_ids_preserved=True,
        query_generators=sorted({r['metadata']['generation']['method'] for r in chunks}),
        external_api_used_for_any_enrichment=any(r['metadata']['generation'].get('external_api_called',False) for r in chunks))
    dump(out/'build_manifest.json',manifest)
    return manifest
