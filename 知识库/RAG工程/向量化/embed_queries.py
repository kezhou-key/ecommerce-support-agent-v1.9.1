"""Local BGE query embeddings and exact cosine retrieval over parent chunks."""
import argparse,hashlib,json,os,sys,time
from datetime import datetime,timezone,timedelta
from importlib.metadata import version
from pathlib import Path

os.environ.setdefault('HF_HUB_OFFLINE','1')
os.environ.setdefault('TOKENIZERS_PARALLELISM','false')
import numpy as np
import torch
from transformers import AutoModel,AutoTokenizer

ROOT=Path(__file__).resolve().parent
if str(ROOT.parent) not in sys.path:sys.path.insert(0,str(ROOT.parent))
from activity_normalization import NORMALIZATION_VERSION,normalize_activity_aliases

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read_rows(path):return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
def save_json(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def save_rows(path,rows):Path(path).write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')

def input_normalization_manifest():
    return dict(version=NORMALIZATION_VERSION,code_sha256=sha(ROOT.parent/'activity_normalization.py'),
                operations=['Unicode NFKC','double11/double12 activity alias canonicalization'])

def source_entries(manifest):
    """Keep the original single-source aliases while checking every source."""
    entries=manifest.get('source_paths')
    if not entries:return [dict(path=manifest['source_path'],sha256=manifest['source_sha256'],document_id=None)]
    result=[]
    for entry in entries:
        if not isinstance(entry,dict):raise ValueError('Source manifest entries must include path and hash')
        path=entry.get('path',entry.get('source_path'));value=entry.get('sha256',entry.get('source_sha256'))
        if not path or not value:raise ValueError('Incomplete source manifest')
        result.append(dict(path=path,sha256=value,document_id=entry.get('document_id')))
    if len({(str(Path(r['path']).resolve()),r['document_id']) for r in result})!=len(result):raise ValueError('Duplicate source manifest entries')
    return result

def sources_for_chunks(chunks):
    entries={}
    for chunk in chunks:
        m=chunk['metadata'];key=m['document_id'];entry=dict(path=m['source_path'],sha256=m['source_sha256'],document_id=key)
        if key in entries and entries[key]!=entry:raise ValueError('Conflicting source metadata for document '+key)
        entries[key]=entry
    for entry in entries.values():
        if sha(entry['path'])!=entry['sha256']:raise ValueError('Canonical source changed: '+entry['document_id'])
    return [entries[key] for key in sorted(entries)]

def scope_matches(metadata,activity_id=None,allow_general=False,document_id=None):
    if document_id is not None and metadata.get('document_id')!=document_id:return False
    activity=metadata.get('activity_id')
    if activity_id=='__general__':return not activity
    return activity_id is None or activity==activity_id or (allow_general and not activity)

class QueryEmbedder:
    def __init__(self):
        self.config=json.loads((ROOT/'embedding_config.json').read_text(encoding='utf-8'))
        self.model_manifest=json.loads((ROOT/'model_manifest.json').read_text(encoding='utf-8'))
        cfg=self.config
        if cfg.get('input_normalization')!=input_normalization_manifest():raise ValueError('Input normalization implementation/config mismatch')
        if self.model_manifest['model_id']!=cfg['model_id']:raise ValueError('Model ID mismatch')
        self.model_path=ROOT/cfg['local_model_path']
        for file in self.model_manifest['files']:
            if sha(self.model_path/file['file'])!=file['sha256']:raise ValueError('Model file checksum mismatch')
        torch.set_num_threads(cfg['cpu_threads']);torch.manual_seed(0)
        self.tokenizer=AutoTokenizer.from_pretrained(self.model_path,local_files_only=True,trust_remote_code=False)
        self.model=AutoModel.from_pretrained(self.model_path,local_files_only=True,trust_remote_code=False,use_safetensors=True).cpu().float().eval()
        if self.model.config.hidden_size!=cfg['dimension']:raise ValueError('Embedding dimension mismatch')

    def encode(self,texts):
        if not texts or any(not isinstance(s,str) or not s.strip() for s in texts):raise ValueError('Expected nonempty texts')
        texts=[normalize_activity_aliases(text) for text in texts]
        lengths=[len(ids) for ids in self.tokenizer(texts,add_special_tokens=True,truncation=False)['input_ids']]
        if max(lengths)>self.config['max_length']:raise ValueError('Text exceeds model context; refuse silent truncation')
        matrices=[];batch_size=self.config['batch_size']
        with torch.inference_mode():
            for start in range(0,len(texts),batch_size):
                inputs=self.tokenizer(texts[start:start+batch_size],padding=True,truncation=False,return_tensors='pt')
                hidden=self.model(**inputs).last_hidden_state[:,0,:]
                vectors=torch.nn.functional.normalize(hidden,p=2,dim=1).cpu().numpy().astype(np.float32)
                matrices.append(vectors)
        return np.concatenate(matrices),lengths

def load_inputs(cfg):
    query_path=Path(cfg['queries_path']);chunk_path=Path(cfg['chunks_path'])
    queries=read_rows(query_path);chunks=read_rows(chunk_path)
    if len(queries)!=cfg['expected_query_count']:raise ValueError('Query count changed; review config before rebuilding')
    chunk_map={r['chunk_id']:r for r in chunks}
    if len(chunk_map)!=len(chunks):raise ValueError('Duplicate chunk IDs')
    if len({r['query_id'] for r in queries})!=len(queries):raise ValueError('Duplicate query IDs')
    if not chunks:raise ValueError('No source chunks')
    sources_for_chunks(chunks)
    source_hash=chunks[0]['metadata']['source_sha256']
    for query in queries:
        parent=chunk_map.get(query['parent_chunk_id'])
        if parent is None or query['query'] not in parent['queries']:raise ValueError('Query has no matching parent')
        if query['intent_modules']!=parent['metadata']['intent_modules']:raise ValueError('Intent metadata mismatch')
        if query.get('document_id',parent['metadata']['document_id'])!=parent['metadata']['document_id']:raise ValueError('Query document mismatch')
    return queries,chunk_map,source_hash

def assert_fresh(cfg,manifest):
    if cfg.get('input_normalization')!=manifest.get('input_normalization') or cfg.get('input_normalization')!=input_normalization_manifest():
        raise ValueError('Input normalization changed; rebuild query embeddings')
    checks=[('queries_path','queries_sha256'),('chunks_path','chunks_sha256')]
    for path_key,hash_key in checks:
        if sha(cfg[path_key])!=manifest[hash_key]:raise ValueError('RAG inputs changed; rebuild query embeddings')
    for entry in source_entries(manifest):
        if sha(entry['path'])!=entry['sha256']:raise ValueError('Canonical source changed; rebuild RAG and embeddings: '+str(entry['document_id']))
    model=json.loads((ROOT/'model_manifest.json').read_text(encoding='utf-8'))
    if model['revision']!=manifest['model_revision']:raise ValueError('Model revision changed; rebuild embeddings')

def build():
    started=time.perf_counter();embedder=QueryEmbedder();cfg=embedder.config
    queries,chunks,source_hash=load_inputs(cfg)
    out=ROOT/'data';out.mkdir(parents=True,exist_ok=True)
    old_manifest_path=out/'embedding_manifest.json';reusable={};old_matrix_sha=None
    if cfg.get('reuse_existing_vectors',True) and old_manifest_path.exists():
        previous=json.loads(old_manifest_path.read_text(encoding='utf-8'))
        for key in ['model_id','dimension','pooling','encoding_mode','max_length','input_normalization']:
            if previous[key]!=cfg[key]:raise ValueError('Cannot reuse vectors after embedding settings changed: '+key)
        if previous['model_revision']!=embedder.model_manifest['revision'] or not previous['normalized']:raise ValueError('Cannot reuse a different model revision or normalization')
        for name,value in previous['files'].items():
            if sha(out/name)!=value:raise ValueError('Reuse vector artifact checksum mismatch: '+name)
        previous_matrix=np.load(out/'query_vectors.npy',allow_pickle=False)
        previous_records=read_rows(out/'query_vectors.jsonl');previous_index=read_rows(out/'query_index.jsonl')
        if previous_matrix.shape!=(len(previous_records),cfg['dimension']) or len(previous_index)!=len(previous_records):raise ValueError('Reuse input shape mismatch')
        if len({r['id'] for r in previous_records})!=len(previous_records):raise ValueError('Duplicate reuse query IDs')
        for i,(record,index) in enumerate(zip(previous_records,previous_index)):
            if record['id']!=index['query_id'] or record['query']!=index['query']:raise ValueError('Reuse row alignment mismatch')
            if not np.array_equal(np.asarray(record['vector'],dtype=np.float32),previous_matrix[i]):raise ValueError('Reuse JSON/NPY mismatch')
            reusable[record['id']]=(record,index,previous_matrix[i].copy())
        old_matrix_sha=previous['files']['query_vectors.npy']
    matrix=np.empty((len(queries),cfg['dimension']),dtype=np.float32);lengths=[None]*len(queries);reused=[];pending=[]
    for i,row in enumerate(queries):
        prior=reusable.get(row['query_id']);parent=chunks[row['parent_chunk_id']]
        if prior and prior[0]['query']==row['query'] and prior[0]['metadata']['parent_chunk_id']==row['parent_chunk_id'] and prior[0]['metadata']['chunk_sha256']==parent['metadata']['chunk_sha256'] and prior[0]['metadata']['intent_modules']==row['intent_modules']:
            matrix[i]=prior[2];lengths[i]=prior[1]['token_count'];reused.append(row['query_id'])
        else:pending.append(i)
    if pending:
        new_vectors,new_lengths=embedder.encode([queries[i]['query'] for i in pending])
        for offset,i in enumerate(pending):matrix[i]=new_vectors[offset];lengths[i]=new_lengths[offset]
    if len(reused)<cfg.get('minimum_reused_queries',0):raise ValueError('Required unchanged query vectors could not be reused')
    norms=np.linalg.norm(matrix,axis=1)
    if matrix.shape!=(len(queries),cfg['dimension']) or not np.isfinite(matrix).all() or not np.allclose(norms,1,atol=1e-5):raise ValueError('Invalid vectors')
    index=[];records=[]
    for i,row in enumerate(queries):
        parent=chunks[row['parent_chunk_id']];m=parent['metadata']
        entry=dict(row_index=i,**row,encoded_text=normalize_activity_aliases(row['query']),
                   input_normalization_version=NORMALIZATION_VERSION,token_count=lengths[i],parent_chunk_sha256=m['chunk_sha256'],
                   vector_origin='reused_unchanged' if row['query_id'] in reused else 'new_inference')
        index.append(entry)
        metadata=dict(parent_chunk_id=row['parent_chunk_id'],article_number=m['article_number'],article_title=m['article_title'],
                      intent_modules=m['intent_modules'],primary_intent=m['primary_intent'],source_sha256=m['source_sha256'],
                      chunk_sha256=m['chunk_sha256'],knowledge_year=m['knowledge_year'])
        metadata.update(document_id=m['document_id'],source_path=m['source_path'],source_file=m['source_file'],activity_id=m.get('activity_id'),
                        activity_label=m.get('activity_label'),temporal_scope=m.get('temporal_scope'),
                        campaign_start=m.get('campaign_start',m.get('structured_facts',{}).get('campaign_start')),
                        campaign_end=m.get('campaign_end'),campaign_end_exclusive=m.get('campaign_end_exclusive'))
        metadata.update({'intent_'+name:1 if name in m['intent_modules'] else 0 for name in ['refund_progress','return_consult','logistics','promo_1111','transfer_human','chitchat']})
        records.append(dict(id=row['query_id'],query=row['query'],encoded_text=normalize_activity_aliases(row['query']),
                            input_normalization_version=NORMALIZATION_VERSION,vector=matrix[i].tolist(),metadata=metadata))
    np.save(out/'query_vectors.npy',matrix,allow_pickle=False)
    save_rows(out/'query_index.jsonl',index);save_rows(out/'query_vectors.jsonl',records)
    manifest=dict(built_at=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
        model_id=cfg['model_id'],model_revision=embedder.model_manifest['revision'],model_format='safetensors',
        records=len(index),dimension=cfg['dimension'],dtype='float32',pooling='CLS',normalized=True,similarity='cosine',
        encoding_mode=cfg['encoding_mode'],indexed_query_prefix='',search_query_prefix='',device='cpu',
        input_normalization=input_normalization_manifest(),
        max_length=cfg['max_length'],min_tokens=min(lengths),max_tokens=max(lengths),truncated_queries=0,
        queries_sha256=sha(cfg['queries_path']),chunks_sha256=sha(cfg['chunks_path']),
        source_path=next(iter(chunks.values()))['metadata']['source_path'],source_sha256=source_hash,
        source_paths=sources_for_chunks(chunks.values()),reused_vectors=len(reused),new_vectors_calculated=len(pending),
        reused_vector_values_exact=True,reuse_source_vector_sha256=old_matrix_sha,
        new_query_ids=[queries[i]['query_id'] for i in pending],
        parent_chunks=len({r['parent_chunk_id'] for r in index}),
        files={p.name:sha(p) for p in [out/'query_vectors.npy',out/'query_index.jsonl',out/'query_vectors.jsonl']},
        versions={p:version(p) for p in ['torch','transformers','numpy','safetensors','tokenizers']},
        elapsed_seconds=round(time.perf_counter()-started,3),external_embedding_api_called=False,
        vectors_calculated=True,content_chunk_vectors_calculated=False,vector_database_created=False)
    assert_fresh(cfg,manifest)
    save_json(out/'embedding_manifest.json',manifest)
    save_json(out/'vector_reuse_audit.json',dict(previous_vector_sha256=old_matrix_sha,reused_query_ids=reused,
        reused_vectors=len(reused),new_vectors=len(pending),all_reused_values_np_array_equal=all(np.array_equal(matrix[i],reusable[row['query_id']][2]) for i,row in enumerate(queries) if row['query_id'] in reused)))
    print(json.dumps({k:manifest[k] for k in ['records','dimension','parent_chunks','reused_vectors','new_vectors_calculated','max_tokens','truncated_queries','elapsed_seconds']},ensure_ascii=False),flush=True)
    return embedder

class VectorRetriever:
    def __init__(self,embedder=None):
        self.embedder=embedder or QueryEmbedder();cfg=self.embedder.config
        self.manifest=json.loads((ROOT/'data'/'embedding_manifest.json').read_text(encoding='utf-8'))
        assert_fresh(cfg,self.manifest)
        for name,digest in self.manifest['files'].items():
            if sha(ROOT/'data'/name)!=digest:raise ValueError('Vector artifact checksum mismatch')
        self.matrix=np.load(ROOT/'data'/'query_vectors.npy',allow_pickle=False)
        self.index=read_rows(ROOT/'data'/'query_index.jsonl')
        self.chunks={r['chunk_id']:r for r in read_rows(cfg['chunks_path'])}
        if self.matrix.shape!=(len(self.index),cfg['dimension']):raise ValueError('Index shape mismatch')

    def search(self,query,intent=None,top_k=3,activity_id=None,allow_general=False,document_id=None):
        if top_k<1:raise ValueError('top_k must be positive')
        if intent and intent not in {'refund_progress','return_consult','logistics','promo_1111','transfer_human','chitchat'}:raise ValueError('Unknown intent')
        vector,_=self.embedder.encode([query]);scores=self.matrix@vector[0]
        order=np.argsort(-scores,kind='stable');result=[];seen=set()
        for pos in order:
            row=self.index[int(pos)];parent=row['parent_chunk_id']
            if (intent and intent not in row['intent_modules']) or parent in seen:continue
            chunk=self.chunks[parent];m=chunk['metadata']
            if not scope_matches(m,activity_id,allow_general,document_id):continue
            seen.add(parent)
            result.append(dict(parent_chunk_id=parent,article_number=m['article_number'],article_title=m['article_title'],
                similarity=round(float(scores[pos]),6),matched_query_id=row['query_id'],matched_query=row['query'],
                document_id=m['document_id'],activity_id=m.get('activity_id'),source_file=m['source_file'],
                intent_modules=m['intent_modules'],answer_context=chunk['answer_context']))
            if len(result)>=top_k:break
        return result

def validate(embedder=None):
    retriever=VectorRetriever(embedder);cfg=retriever.embedder.config;m=retriever.manifest
    queries,chunks,_=load_inputs(cfg);matrix=retriever.matrix;index=retriever.index
    if len(index)!=len(queries) or [r['query_id'] for r in index]!=[r['query_id'] for r in queries]:raise AssertionError('Query row alignment mismatch')
    if any(r.get('encoded_text')!=normalize_activity_aliases(r['query']) or r.get('input_normalization_version')!=NORMALIZATION_VERSION for r in index):
        raise AssertionError('Stored query text normalization differs from search normalization')
    if not np.isfinite(matrix).all() or not np.allclose(np.linalg.norm(matrix,axis=1),1,atol=1e-5):raise AssertionError('Invalid normalized vectors')
    json_vectors=read_rows(ROOT/'data'/'query_vectors.jsonl')
    if len(json_vectors)!=len(index):raise AssertionError('Export record count mismatch')
    for i,(record,row) in enumerate(zip(json_vectors,index)):
        if record['id']!=row['query_id'] or not np.array_equal(np.asarray(record['vector'],dtype=np.float32),matrix[i]):raise AssertionError('JSONL differs from NPY')
        if row['parent_chunk_sha256']!=chunks[row['parent_chunk_id']]['metadata']['chunk_sha256']:raise AssertionError('Stale parent mapping')
    new_ids=set(m.get('new_query_ids',[]));eligible_samples=[i for i,row in enumerate(index) if row['query_id'] in new_ids]
    sample_positions=([eligible_samples[0],eligible_samples[len(eligible_samples)//2],eligible_samples[-1]] if eligible_samples else [])
    if sample_positions:
        repeated,_=retriever.embedder.encode([index[i]['query'] for i in sample_positions])
        if not np.allclose(repeated,matrix[sample_positions],atol=2e-5):raise AssertionError('Repeated inference differs')
    # Reuse prior constructed plumbing cases unchanged, not a formal acceptance set.
    cases=json.loads(Path(cfg['smoke_cases_path']).read_text(encoding='utf-8'));smoke=[]
    for case in cases:
        document_id=case.get('expected_document_id','platform_rules_2026')
        result=retriever.search(case['query'],case['intent'],3,document_id=document_id)
        returned=[r['article_number'] for r in result if r['document_id']==document_id]
        smoke.append(dict(query=case['query'],intent=case['intent'],expected_articles=case['expected_articles'],
            top3_articles=returned,hit=any(n in case['expected_articles'] for n in returned),top1_similarity=result[0]['similarity'] if result else None))
    complaint=retriever.search('你们这质量就这样？','transfer_human',3,document_id='platform_rules_2026')
    report=dict(validated_at=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
        status='PASS',vectors=matrix.shape[0],dimension=matrix.shape[1],parent_chunks=m['parent_chunks'],
        finite=True,unit_norm_min=float(np.linalg.norm(matrix,axis=1).min()),unit_norm_max=float(np.linalg.norm(matrix,axis=1).max()),
        truncated_queries=0,npy_jsonl_identical=True,query_id_alignment=True,parent_mapping_valid=True,
        repeated_inference_consistent=True,repeated_inference_samples=len(sample_positions),source_unchanged=True,
        all_sources_verified=len(source_entries(m)),reused_vectors=m.get('reused_vectors',0),new_vectors_calculated=m.get('new_vectors_calculated',len(index)),
        bm25_cases_reused_for_dense_smoke=len(smoke),dense_smoke_top3_hits=sum(c['hit'] for c in smoke),
        complaint_case_top3_articles=[r['article_number'] for r in complaint],
        limitation='Constructed regression cases, not independent retrieval acceptance; similarity is not intent confidence or probability')
    save_json(ROOT/'data'/'vector_validation.json',report);save_json(ROOT/'data'/'vector_smoke.json',smoke)
    save_json(ROOT/'data'/'example_complaint_search.json',complaint)
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    return report

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['build','validate','search'])
    parser.add_argument('query',nargs='?');parser.add_argument('--intent');parser.add_argument('--top-k',type=int,default=3)
    parser.add_argument('--activity-id');parser.add_argument('--allow-general',action='store_true');parser.add_argument('--document-id')
    args=parser.parse_args()
    if args.command=='build':validate(build())
    elif args.command=='validate':validate()
    else:
        if not args.query:parser.error('search requires a query')
        print(json.dumps(VectorRetriever().search(args.query,args.intent,args.top_k,args.activity_id,args.allow_general,args.document_id),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
