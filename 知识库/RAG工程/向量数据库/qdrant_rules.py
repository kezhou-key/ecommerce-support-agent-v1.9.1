"""Persist existing query vectors in Qdrant Local and retrieve original rules."""
import argparse,hashlib,importlib.util,json,sys,time,uuid
from collections import Counter
from contextlib import closing
from datetime import datetime,timezone,timedelta
from importlib.metadata import version
from pathlib import Path
import numpy as np
from qdrant_client import QdrantClient,models

ROOT=Path(__file__).resolve().parent
if str(ROOT.parent) not in sys.path:sys.path.insert(0,str(ROOT.parent))
from activity_normalization import NORMALIZATION_VERSION,normalize_activity_aliases
INTENTS=['refund_progress','return_consult','logistics','promo_1111','transfer_human','chitchat']

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def rows(path):return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
def dump(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def now():return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')
def require(condition,message):
    if not condition:raise ValueError(message)
def point_id(query_id):return str(uuid.uuid5(uuid.NAMESPACE_URL,'ecommerce-rule-query:'+query_id))
def source_entries(manifest):
    entries=manifest.get('source_paths')
    if not entries:return [dict(path=manifest['source_path'],sha256=manifest['source_sha256'],document_id=None)]
    result=[]
    for entry in entries:
        require(isinstance(entry,dict),'Source manifest entries must include path and hash')
        path=entry.get('path',entry.get('source_path'));value=entry.get('sha256',entry.get('source_sha256'))
        require(path and value,'Incomplete source manifest')
        result.append(dict(path=path,sha256=value,document_id=entry.get('document_id')))
    require(len({(str(Path(r['path']).resolve()),r['document_id']) for r in result})==len(result),'Duplicate source entries')
    return result

def scope_matches(metadata,activity_id=None,allow_general=False,document_id=None):
    if document_id is not None and metadata.get('document_id')!=document_id:return False
    activity=metadata.get('activity_id')
    if activity_id=='__general__':return not activity
    return activity_id is None or activity==activity_id or (allow_general and not activity)

def intent_filter(intent=None,activity_id=None,allow_general=False,document_id=None):
    must=[]
    if intent is not None:
        require(intent in INTENTS,'Unknown intent module')
        must.append(models.FieldCondition(key='intent_modules',match=models.MatchValue(value=intent)))
    if document_id is not None:
        require(isinstance(document_id,str) and bool(document_id),'Invalid document ID')
        must.append(models.FieldCondition(key='document_id',match=models.MatchValue(value=document_id)))
    if activity_id is not None:
        require(isinstance(activity_id,str) and bool(activity_id),'Invalid activity ID')
        general=models.IsEmptyCondition(is_empty=models.PayloadField(key='activity_id'))
        if activity_id=='__general__':must.append(general)
        else:
            activity=models.FieldCondition(key='activity_id',match=models.MatchValue(value=activity_id))
            must.append(models.Filter(should=[activity,general]) if allow_general else activity)
    return models.Filter(must=must) if must else None

class Assets:
    def __init__(self):
        self.cfg=json.loads((ROOT/'database_config.json').read_text(encoding='utf-8'))
        self.embedding_dir=Path(self.cfg['embedding_directory'])
        self.em=json.loads((self.embedding_dir/'data'/'embedding_manifest.json').read_text(encoding='utf-8'))
        self.ec=json.loads((self.embedding_dir/'embedding_config.json').read_text(encoding='utf-8'))
        self.check_fresh()
        for name,digest in self.em['files'].items():require(sha(self.embedding_dir/'data'/name)==digest,'Embedding file checksum mismatch')
        self.records=rows(self.embedding_dir/'data'/'query_vectors.jsonl')
        self.matrix=np.load(self.embedding_dir/'data'/'query_vectors.npy',allow_pickle=False)
        self.chunks={r['chunk_id']:r for r in rows(self.ec['chunks_path'])}
        expected_sources={}
        for parent in self.chunks.values():
            m=parent['metadata'];entry=dict(path=m['source_path'],sha256=m['source_sha256'],document_id=m['document_id'])
            if m['document_id'] in expected_sources:require(expected_sources[m['document_id']]==entry,'Conflicting source metadata')
            expected_sources[m['document_id']]=entry
        if self.em.get('source_paths'):
            require({r['document_id']:r for r in source_entries(self.em)}==expected_sources,'Source manifest does not cover all documents')
        bank=rows(self.ec['queries_path']);query_map={r['query_id']:r for r in bank}
        require(len(self.records)==self.cfg['expected_vectors']==len(query_map),'Input count mismatch')
        require(self.matrix.shape==(len(self.records),self.cfg['dimension']),'Vector shape mismatch')
        require(np.isfinite(self.matrix).all() and np.allclose(np.linalg.norm(self.matrix,axis=1),1,atol=1e-5),'Invalid normalized vectors')
        require(len({r['id'] for r in self.records})==len(self.records),'Duplicate query IDs')
        for i,record in enumerate(self.records):
            query=query_map[record['id']];m=record['metadata'];parent=self.chunks[m['parent_chunk_id']]
            require(record.get('encoded_text')==normalize_activity_aliases(query['query']),'Vector text normalization mismatch')
            require(record.get('input_normalization_version')==NORMALIZATION_VERSION,'Vector normalization version mismatch')
            require(query['query']==record['query'] and query['parent_chunk_id']==parent['chunk_id'],'Broken query-parent mapping')
            require(query['intent_modules']==m['intent_modules']==parent['metadata']['intent_modules'],'Inconsistent intents')
            require(m['chunk_sha256']==parent['metadata']['chunk_sha256'],'Stale parent metadata')
            require(m['source_sha256']==parent['metadata']['source_sha256'],'Wrong source hash on vector')
            require(m.get('document_id',parent['metadata']['document_id'])==parent['metadata']['document_id'],'Wrong source document on vector')
            require(m.get('activity_id',parent['metadata'].get('activity_id'))==parent['metadata'].get('activity_id'),'Wrong activity on vector')
            require(np.array_equal(np.asarray(record['vector'],dtype=np.float32),self.matrix[i]),'JSONL and NPY vector differ')
        fingerprint=dict(source=self.em['source_sha256'],queries=self.em['queries_sha256'],chunks=self.em['chunks_sha256'],vectors=self.em['files'],model=self.em['model_revision'],input_normalization=self.em['input_normalization'])
        if self.em.get('source_paths'):fingerprint['source_paths']=source_entries(self.em)
        self.fingerprint=hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest()
        self.collection=self.cfg['collection_prefix']+'_'+self.fingerprint[:12]
        self.db_path=ROOT/self.cfg['storage_directory'];self.embedder=None

    def check_fresh(self):
        normalization=dict(version=NORMALIZATION_VERSION,code_sha256=sha(ROOT.parent/'activity_normalization.py'),
                           operations=['Unicode NFKC','double11/double12 activity alias canonicalization'])
        require(self.ec.get('input_normalization')==self.em.get('input_normalization')==normalization,'Input normalization changed; rebuild embeddings and database')
        for entry in source_entries(self.em):
            require(sha(entry['path'])==entry['sha256'],'Canonical source changed; rebuild RAG and embeddings: '+str(entry['document_id']))
        for path_key,hash_key in [('queries_path','queries_sha256'),('chunks_path','chunks_sha256')]:
            require(sha(self.ec[path_key])==self.em[hash_key],'RAG inputs changed; rebuild embeddings and database')
        model=json.loads((self.embedding_dir/'model_manifest.json').read_text(encoding='utf-8'))
        require(model['revision']==self.em['model_revision'],'Model revision changed')
        for key in ['model_id','dimension','pooling','encoding_mode','max_length']:
            require(self.ec[key]==self.em[key],'Embedding settings changed: '+key)
        require(self.ec['normalize_embeddings'] is True and self.em['normalized'] is True,'Normalization settings differ')

    def encode(self,texts):
        if self.embedder is None:
            spec=importlib.util.spec_from_file_location('ecommerce_query_embedder',self.embedding_dir/'embed_queries.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            self.embedder=module.QueryEmbedder()
        return self.embedder.encode(texts)[0]

    def payload(self,record):
        parent=self.chunks[record['metadata']['parent_chunk_id']];m=parent['metadata']
        return dict(record_type='synthetic_query',query_id=record['id'],query=record['query'],
            encoded_query=record['encoded_text'],input_normalization_version=NORMALIZATION_VERSION,
            document_id=m['document_id'],activity_id=m.get('activity_id'),activity_label=m.get('activity_label'),
            temporal_scope=m.get('temporal_scope'),campaign_start=m.get('campaign_start',m.get('structured_facts',{}).get('campaign_start')),
            campaign_end=m.get('campaign_end'),campaign_end_exclusive=m.get('campaign_end_exclusive'),
            parent_chunk_id=parent['chunk_id'],primary_intent=m['primary_intent'],intent_modules=m['intent_modules'],
            article_number=m['article_number'],article_title=m['article_title'],chapter_number=m['chapter_number'],
            chapter_title=m['chapter_title'],source_file=m['source_file'],source_path=m['source_path'],
            source_sha256=m['source_sha256'],chunk_sha256=m['chunk_sha256'],line_start=m['line_start'],line_end=m['line_end'],
            knowledge_year=m['knowledge_year'],policy_authority=m['policy_authority'],structured_facts=m['structured_facts'],
            review_flags=m['review_flags'],original_text=parent['text'],answer_context=parent['answer_context'],
            embedding_model=self.em['model_id'],embedding_revision=self.em['model_revision'],dataset_fingerprint=self.fingerprint)

    def manifest(self):return dict(created_at=now(),database='Qdrant Local',qdrant_client_version=version('qdrant-client'),
        collection=self.collection,storage_directory=self.cfg['storage_directory'],dataset_fingerprint=self.fingerprint,
        vector_count=len(self.records),dimension=self.cfg['dimension'],distance='Cosine',
        parent_chunks=len({r['metadata']['parent_chunk_id'] for r in self.records}),
        model_id=self.em['model_id'],model_revision=self.em['model_revision'],source_sha256=self.em['source_sha256'],
        input_normalization=self.em['input_normalization'],encoding_mode=self.em['encoding_mode'],
        source_paths=source_entries(self.em),document_count=len(source_entries(self.em)),
        queries_sha256=self.em['queries_sha256'],chunks_sha256=self.em['chunks_sha256'],
        query_vector_sha256=self.em['files']['query_vectors.npy'],all_payloads_include_original_rules=True,
        intent_filter_field='intent_modules',group_by='parent_chunk_id',cloud_service_used=False)

def ingest(assets=None):
    assets=assets or Assets();assets.check_fresh()
    # New datasets receive new collections; never delete an existing collection.
    with closing(QdrantClient(path=str(assets.db_path))) as client:
        if client.collection_exists(assets.collection):
            audit(client,assets)
            print(json.dumps(dict(status='existing_dataset_verified',collection=assets.collection,vectors=len(assets.records))))
        else:
            client.create_collection(collection_name=assets.collection,
                vectors_config=models.VectorParams(size=assets.cfg['dimension'],distance=models.Distance.COSINE))
            for start in range(0,len(assets.records),64):
                client.upsert(collection_name=assets.collection,wait=True,points=[
                    models.PointStruct(id=point_id(r['id']),vector=r['vector'],payload=assets.payload(r))
                    for r in assets.records[start:start+64]])
            audit(client,assets)
            print(json.dumps(dict(status='inserted',collection=assets.collection,vectors=len(assets.records))))
    assets.check_fresh();dump(ROOT/'data'/'database_manifest.json',assets.manifest())
    return assets

def audit(client,assets):
    info=client.get_collection(assets.collection)
    require(info.config.params.vectors.size==512 and info.config.params.vectors.distance==models.Distance.COSINE,'Collection vector config mismatch')
    require(client.count(assets.collection,exact=True).count==len(assets.records),'Stored point count mismatch')
    stored={};offset=None
    while True:
        points,offset=client.scroll(assets.collection,limit=128,offset=offset,with_payload=True,with_vectors=True)
        for point in points:stored[str(point.id)]=point
        if offset is None:break
    require(len(stored)==len(assets.records),'Stored point IDs mismatch')
    for record in assets.records:
        point=stored[point_id(record['id'])]
        require(point.payload==assets.payload(record),'Stored payload differs from its query or original rule')
        require(np.allclose(point.vector,record['vector'],atol=2e-6),'Stored vector differs from imported vector')
    counts={}
    for intent in INTENTS:
        expected=sum(intent in r['metadata']['intent_modules'] for r in assets.records)
        actual=client.count(assets.collection,count_filter=intent_filter(intent),exact=True).count
        require(actual==expected,'Intent filter count mismatch: '+intent);counts[intent]=actual
    scopes={}
    for activity in ['double11_2026','double12_2026','__general__']:
        for allow_general in ([False] if activity=='__general__' else [False,True]):
            expected=sum(scope_matches(record['metadata'],activity,allow_general) for record in assets.records)
            actual=client.count(assets.collection,count_filter=intent_filter(activity_id=activity,allow_general=allow_general),exact=True).count
            require(actual==expected,'Activity filter count mismatch: '+activity)
            scopes[activity+('_with_general' if allow_general else '')]=actual
    return dict(vectors=len(stored),parents=len({p.payload['parent_chunk_id'] for p in stored.values()}),
        all_vectors_and_payloads_verified=True,intent_filter_counts=counts,activity_filter_counts=scopes)

class RulesRetriever:
    def __init__(self,assets=None):
        self.assets=assets or Assets()
        manifest=json.loads((ROOT/'data'/'database_manifest.json').read_text(encoding='utf-8'))
        require(manifest['dataset_fingerprint']==self.assets.fingerprint and manifest['collection']==self.assets.collection,'Database dataset is stale; ingest current embeddings')
        self.client=QdrantClient(path=str(self.assets.db_path))
        if not self.client.collection_exists(self.assets.collection):
            self.client.close();raise ValueError('Collection missing; run ingest first')
    def close(self):self.client.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def search_vector(self,vector,intent=None,top_k=3,activity_id=None,allow_general=False,document_id=None):
        require(1<=top_k<=len(self.assets.chunks),'top_k exceeds chunk count')
        result=self.client.query_points_groups(collection_name=self.assets.collection,query=np.asarray(vector,dtype=np.float32).tolist(),
            query_filter=intent_filter(intent,activity_id,allow_general,document_id),group_by='parent_chunk_id',group_size=1,limit=top_k,
            with_payload=True,with_vectors=False)
        matches=[]
        for group in result.groups:
            hit=group.hits[0];p=hit.payload;parent=self.assets.chunks[p['parent_chunk_id']]
            require(p['answer_context']==parent['answer_context'] and p['chunk_sha256']==parent['metadata']['chunk_sha256'],'Retrieved original rule changed')
            matches.append(dict(parent_chunk_id=p['parent_chunk_id'],article_number=p['article_number'],article_title=p['article_title'],
                document_id=p['document_id'],activity_id=p.get('activity_id'),activity_label=p.get('activity_label'),
                campaign_start=p.get('campaign_start'),campaign_end=p.get('campaign_end'),campaign_end_exclusive=p.get('campaign_end_exclusive'),
                similarity=float(hit.score),matched_query_id=p['query_id'],matched_query=p['query'],
                primary_intent=p['primary_intent'],intent_modules=p['intent_modules'],source_file=p['source_file'],
                source_lines=[p['line_start'],p['line_end']],answer_context=p['answer_context'],review_flags=p['review_flags']))
        return matches
    def search(self,question,intent=None,top_k=3,activity_id=None,allow_general=False,document_id=None):
        self.assets.check_fresh();return self.search_vector(self.assets.encode([question])[0],intent,top_k,activity_id,allow_general,document_id)

def evaluate():
    assets=Assets()
    with RulesRetriever(assets) as retriever:
        integrity=audit(retriever.client,assets)
        suites={
            'regression':json.loads(Path(assets.ec['smoke_cases_path']).read_text(encoding='utf-8')),
            'new_questions':json.loads((ROOT/'retrieval_test_cases.json').read_text(encoding='utf-8'))}
        indexed_queries={r['query'] for r in assets.records}
        require(not indexed_queries.intersection(c['query'] for c in suites['new_questions']),'New questions must not exactly duplicate indexed queries')
        details=[];summary={}
        for suite,cases in suites.items():
            vectors=assets.encode([c['query'] for c in cases]);totals={}
            for mode in ['without_intent','with_intent']:
                results=[]
                for case,vector in zip(cases,vectors):
                    intent=case['intent'] if mode=='with_intent' else None
                    document_id=case.get('expected_document_id','platform_rules_2026')
                    activity_id=case.get('activity_id');allow_general=case.get('allow_general',False)
                    started=time.perf_counter();matches=retriever.search_vector(vector,intent,3,activity_id,allow_general,document_id)
                    latency=(time.perf_counter()-started)*1000;articles=[r['article_number'] for r in matches]
                    require(len({r['parent_chunk_id'] for r in matches})==len(matches),'Duplicate parent chunks')
                    if intent:require(all(intent in r['intent_modules'] for r in matches),'Intent filter leaked')
                    expected=case['expected_articles'];ranks=[i+1 for i,r in enumerate(matches) if r['document_id']==document_id and r['article_number'] in expected]
                    # Check actual database score against exact cosine reference.
                    eligible=[i for i,r in enumerate(assets.records) if (intent is None or intent in r['metadata']['intent_modules']) and scope_matches(r['metadata'],activity_id,allow_general,document_id)]
                    ref=float((assets.matrix[eligible]@vector).max())
                    require(bool(matches) and abs(matches[0]['similarity']-ref)<2e-5,'Qdrant score differs from cosine reference')
                    result=dict(suite=suite,mode=mode,query=case['query'],intent_filter=intent,expected_articles=expected,
                        top3_articles=articles,hit_at_1=bool(articles and articles[0] in expected),hit_at_3=bool(ranks),
                        reciprocal_rank=1/min(ranks) if ranks else 0,db_search_ms=round(latency,3),matches=matches)
                    results.append(result);details.append(result)
                totals[mode]=dict(cases=len(results),hits_at_1=sum(r['hit_at_1'] for r in results),hits_at_3=sum(r['hit_at_3'] for r in results),
                    mrr_at_3=round(sum(r['reciprocal_rank'] for r in results)/len(results),4),
                    average_db_search_ms=round(sum(r['db_search_ms'] for r in results)/len(results),3))
            summary[suite]=totals
        report=dict(tested_at=now(),database='Qdrant Local',qdrant_client_version=version('qdrant-client'),
            collection=assets.collection,dimension=512,integrity=integrity,disk_reopen_verified=True,
            exact_cosine_score_consistency=True,parent_dedup_verified=True,source_unchanged=True,
            retrieval=summary,intent_model_invoked=False,external_api_called=False,
            limitations=['Constructed local cases, not real customer acceptance data',
                'with_intent uses manually labelled correct intents; does not measure intent classifier accuracy',
                'Similarity is a ranking score, not confidence; no calibrated rejection threshold'])
    dump(ROOT/'data'/'retrieval_results.json',details);dump(ROOT/'data'/'validation_report.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report,details

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['ingest','test','search','audit'])
    parser.add_argument('query',nargs='?');parser.add_argument('--intent',choices=INTENTS);parser.add_argument('--top-k',type=int,default=3)
    parser.add_argument('--activity-id');parser.add_argument('--allow-general',action='store_true');parser.add_argument('--document-id')
    args=parser.parse_args()
    if args.command=='ingest':ingest()
    elif args.command=='test':
        evaluate()
    else:
        with RulesRetriever() as retriever:
            if args.command=='audit':print(json.dumps(audit(retriever.client,retriever.assets),ensure_ascii=False,indent=2))
            else:
                if not args.query:parser.error('search requires a user question')
                print(json.dumps(retriever.search(args.query,args.intent,args.top_k,args.activity_id,args.allow_general,args.document_id),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
