"""Adapters to the actual local BERT, BGE/Qdrant and an optional real LLM."""
import copy,hashlib,importlib.util,json,math,os,re,shutil,sys,threading,time
from collections import Counter
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlsplit
from campaign_policy import eligible,GENERAL

LABELS={'refund_progress':'退款进度','return_consult':'退换货咨询','logistics':'物流查询','promo_1111':'活动优惠','transfer_human':'转人工','chitchat':'闲聊'}

def import_file(name,path):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

class Services:
    def __init__(self,config,data):
        self.config=config;self.data=Path(data);self.lock=threading.RLock();self.state='loading';self.error=None
        self.classifier=None;self.client=None;self.assets=None;self.reranker=None
        self.vector_calls=0;self.bert_calls=0;self.rerank_calls=0
        threading.Thread(target=self.load,daemon=True).start()
    def load(self):
        try:
            with self.lock:
                model=Path(self.config['intent_model_root']);rag=Path(self.config['rag_root'])
                for folder in [model,model/'manual_chat',rag,rag/'向量数据库']:
                    if str(folder) not in sys.path:sys.path.insert(0,str(folder))
                from predict import IntentClassifier
                from routing_policy import apply_routing,complaint_match
                from qdrant_rules import Assets,intent_filter
                from qdrant_client import QdrantClient
                from qdrant_client import models
                self.models=models;self.intent_filter=intent_filter;self.route=apply_routing;self.complaint_match=complaint_match
                self.classifier=IntentClassifier(model/'model')
                self.assets=Assets();self.assets.check_fresh()
                sources=self.assets.em.get('source_paths') or [dict(path=self.assets.em['source_path'])]
                declared={Path(item['path'] if isinstance(item,dict) else item).resolve() for item in sources}
                configured=self.config.get('knowledge_sources')
                if Path(self.config['knowledge_source']).resolve() not in declared:raise ValueError('知识源与指定文档不一致')
                if configured and declared!={Path(item['path'] if isinstance(item,dict) else item).resolve() for item in configured}:raise ValueError('知识源清单与指定文档不一致')
                # Use a private exact copy so this UI does not lock the engineering database.
                original=rag/'向量数据库'/'storage';snapshot=self.data/'knowledge_snapshots'/self.assets.fingerprint[:12]
                metadata=json.loads((original/'meta.json').read_text(encoding='utf-8'))
                metadata['collections']={self.assets.collection:metadata['collections'][self.assets.collection]};metadata['aliases']={}
                old=original/'collection'/self.assets.collection/'storage.sqlite';new=snapshot/'collection'/self.assets.collection/'storage.sqlite'
                old_hash=digest(old)
                if not new.exists():
                    new.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(old,new)
                    (snapshot/'meta.json').write_text(json.dumps(metadata),encoding='utf-8')
                if digest(new)!=old_hash:raise ValueError('知识索引快照与当前数据库不一致')
                self.client=QdrantClient(path=str(snapshot))
                lexical=import_file('lab_bm25',rag/'search.py');self.bm25=lexical.Retriever()
                self.normalize_query=lexical.normalize_activity_aliases
                self.bm25_code_path=rag/'search.py';self.bm25_code_sha=digest(self.bm25_code_path)
                rerank_module=import_file('lab_bge_reranker',rag/'重排/reranker.py')
                self.reranker=rerank_module.LocalBGEreranker(rag/'重排/reranker_config.json')
                # Warm embedding once, no remote model downloads.
                self.assets.encode(['模型预热'])
                self.state='ready'
        except Exception as error:self.error=f'{type(error).__name__}: {error}';self.state='error'
    def close(self):
        if self.client:self.client.close()
    def status(self):
        return dict(status=self.state,error=self.error,intent_model='BERT · 本地模型',embedding_model='BGE-small-zh-v1.5',
            query_count=len(self.assets.records) if self.assets else 0,chunk_count=len(self.assets.chunks) if self.assets else 0,
            knowledge_file=Path(self.config['knowledge_source']).name,collection=self.assets.collection if self.assets else None,
            knowledge_files=[Path(item['path'] if isinstance(item,dict) else item).name for item in (self.config.get('knowledge_sources') or [self.config['knowledge_source']])],
            bert_calls=self.bert_calls,vector_calls=self.vector_calls,rerank_calls=self.rerank_calls,
            reranker=self.reranker.status() if self.reranker else None)
    def predict(self,text):
        if self.state!='ready':raise RuntimeError('模型正在加载，请稍候' if self.state=='loading' else self.error)
        with self.lock:
            start=time.perf_counter();result=self.route(text,self.classifier.predict(text));self.bert_calls+=1
            result.pop('text',None);result['latency_ms']=round((time.perf_counter()-start)*1000,1);return result
    def rag(self,query,intent,state,threshold,activity_id=None,allow_general=False):
        import numpy as np
        with self.lock:
            self.assets.check_fresh();self.reranker.check_fresh();start=time.perf_counter()
            if getattr(self,'bm25_code_path',None) and digest(self.bm25_code_path)!=self.bm25_code_sha:
                raise RuntimeError('BM25 implementation changed; reload the service')
            normalized_query=self.normalize_query(query)
            config=self.reranker.config
            pipeline_version=hashlib.sha256(json.dumps(dict(dataset=self.assets.fingerprint,
                bm25=self.bm25.fingerprint,bm25_code=getattr(self,'bm25_code_sha',None),
                reranker=self.reranker.fingerprint,configuration=config),sort_keys=True).encode()).hexdigest()
            if activity_id is None:activity_id=(state.get('active_task') or {}).get('campaign_id') or GENERAL
            scope=dict(activity_id=activity_id,allow_general=bool(allow_general))
            def allowed(parent):
                chunk=self.assets.chunks.get(str(parent)) or self.assets.chunks.get(parent)
                if not chunk:return False
                meta=chunk.get('metadata') or {}
                return intent in meta.get('intent_modules',[]) and eligible(meta,activity_id,allow_general)
            cache=state.get('rag_cache',{});mode='full';vector=None
            valid_cache=(cache.get('intent')==intent and cache.get('version')==self.assets.fingerprint
                and cache.get('pipeline_version')==pipeline_version and cache.get('activity_scope')==scope)
            cached_candidates=[hit for hit in cache.get('candidates',[]) if allowed(hit['parent_chunk_id'])]
            cached_hits=[hit for hit in cache.get('hits',[]) if allowed(hit['parent_chunk_id'])]
            valid_cache=valid_cache and all(isinstance(hit.get('rerank_logit'),(int,float)) and math.isfinite(hit['rerank_logit'])
                for hit in cached_candidates+cached_hits)
            if valid_cache and cache.get('query')==normalized_query:
                mode='direct';hits=copy.deepcopy(cached_hits);candidates=copy.deepcopy(cached_candidates)
                cache['candidates']=cached_candidates;cache['hits']=cached_hits
                rerank_observation=dict(cache['rerank_observation'],cache_reused=True,current_request_elapsed_ms=0)
            else:
                vector=self.assets.encode([normalized_query])[0];self.vector_calls+=1
                if valid_cache and cache.get('vector'):
                    cos=float(vector@np.asarray(cache['vector'],dtype=np.float32))
                    if cos>.85:mode='rerank'
                if mode=='rerank':
                    # The local normalized matrix covers the full permitted corpus;
                    # do not trap a similar new question in the old ten candidates.
                    allowed_parents={key for key in self.assets.chunks if allowed(key)}
                    scores=self.assets.matrix@vector;best={}
                    for idx,record in enumerate(self.assets.records):
                        parent=record['metadata']['parent_chunk_id']
                        if parent in allowed_parents and (parent not in best or scores[idx]>best[parent][0]):best[parent]=(float(scores[idx]),record['query'])
                    dense=[]
                    for parent,(score,matched) in sorted(best.items(),key=lambda item:-item[1][0]):
                        m=self.assets.chunks[parent]['metadata'];dense.append(dict(parent_chunk_id=parent,score=score,matched_query=matched,article_number=m['article_number'],article_title=m['article_title']))
                else:
                    filt=self.intent_filter(intent,activity_id=activity_id,allow_general=allow_general)
                    groups=self.client.query_points_groups(collection_name=self.assets.collection,query=vector.tolist(),query_filter=filt,
                        group_by='parent_chunk_id',group_size=1,limit=20,with_payload=True).groups
                    dense=[dict(parent_chunk_id=g.id,score=float(g.hits[0].score),matched_query=g.hits[0].payload['query'],
                        article_number=g.hits[0].payload['article_number'],article_title=g.hits[0].payload['article_title']) for g in groups if allowed(g.id)]
                lexical=[item for item in self.bm25.search(normalized_query,intent,20,activity_id=activity_id,allow_general=allow_general)
                    if allowed(item['chunk_id'])];ranked={}
                rrf_k=float(config['rrf_k']);dense_weight=float(config['dense_weight']);lexical_weight=float(config['bm25_weight'])
                for rank,item in enumerate(dense,1):
                    ranked[item['parent_chunk_id']]=dict(item,dense_score=item['score'],fusion_score=dense_weight/(rrf_k+rank),dense_rank=rank)
                for rank,item in enumerate(lexical,1):
                    parent=item['chunk_id']
                    if not allowed(parent):continue
                    if parent not in ranked:
                        # A lexical-only recall is legitimate. Compute its query
                        # cosine for the separate recall gate, without assigning
                        # an invented dense rank or dense RRF contribution.
                        indexes=[i for i,row in enumerate(self.assets.records) if row['metadata']['parent_chunk_id']==parent]
                        values=[(float(self.assets.matrix[i]@vector),self.assets.records[i]['query']) for i in indexes]
                        best=max(values,default=(None,None),key=lambda pair:pair[0] if pair[0] is not None else -math.inf)
                        meta=self.assets.chunks[parent]['metadata']
                        ranked[parent]=dict(parent_chunk_id=parent,score=best[0],dense_score=best[0],matched_query=best[1],
                            article_number=meta['article_number'],article_title=meta['article_title'],fusion_score=0,dense_rank=None)
                    ranked[parent]['fusion_score']+=lexical_weight/(rrf_k+rank);ranked[parent]['bm25_rank']=rank
                    ranked[parent]['bm25_score']=item.get('score')
                    if item.get('score_details') is not None:ranked[parent]['bm25_score_details']=item['score_details']
                candidates=sorted(ranked.values(),key=lambda h:(-h['fusion_score'],str(h['parent_chunk_id'])))[:int(config['candidate_limit'])]
                for hit in candidates:
                    chunk=self.assets.chunks[hit['parent_chunk_id']];hit['text']=chunk['text'];hit['answer_context']=chunk['answer_context'];hit['metadata']=chunk['metadata']
                    hit.update({key:chunk['metadata'].get(key) for key in ['document_id','activity_id','source_file','source_path','source_sha256','campaign_start','campaign_end','campaign_end_exclusive']})
                for position,hit in enumerate(candidates,1):hit['fusion_rank']=position
                candidates,rerank_observation=self.reranker.rank(normalized_query,candidates)
                self.rerank_calls=getattr(self,'rerank_calls',0)+1
                rerank_observation=dict(rerank_observation,cache_reused=False)
                hits=candidates[:int(config['top_k'])]
                state['rag_cache']=dict(intent=intent,version=self.assets.fingerprint,pipeline_version=pipeline_version,
                    activity_scope=scope,query=normalized_query,vector=vector.tolist(),candidates=candidates,hits=hits,
                    rerank_observation=rerank_observation)
            dense_values=[hit['score'] for hit in candidates if isinstance(hit.get('score'),(int,float)) and math.isfinite(hit['score'])]
            best_dense=max(dense_values,default=None)
            recall_passed=best_dense is not None and best_dense>=float(threshold)
            rerank_min=config.get('minimum_relevance_logit')
            rerank_passed=bool(hits) and (rerank_min is None or hits[0]['rerank_logit']>=float(rerank_min))
            qualified=bool(hits and recall_passed and rerank_passed)
            return dict(query=query,normalized_query=normalized_query,hits=hits if qualified else [],candidates=candidates,
                best_score=best_dense,best_rerank_logit=hits[0]['rerank_logit'] if hits else None,candidate_count=len(candidates),
                candidate_summary=[{k:hit.get(k) for k in ['parent_chunk_id','article_number','article_title','score','dense_score',
                    'fusion_score','fusion_rank','dense_rank','bm25_rank','bm25_score','rerank_score','rerank_logit','rerank_rank',
                    'matched_query','document_id','activity_id','source_file']} for hit in candidates],
                cache_mode=mode,latency_ms=round((time.perf_counter()-start)*1000,1),passed=qualified,threshold=threshold,
                recall_gate=dict(metric='best_candidate_dense_cosine',value=best_dense,threshold=float(threshold),passed=recall_passed),
                rerank_gate=dict(metric='cross_encoder_raw_logit',value=hits[0]['rerank_logit'] if hits else None,
                    threshold=rerank_min,threshold_calibrated=rerank_min is not None,passed=rerank_passed),
                activity_scope=scope,version=self.assets.fingerprint,pipeline_version=pipeline_version,
                reranker=self.reranker.status()['model_id'],rerank_observation=rerank_observation,
                source=list(dict.fromkeys(hit.get('source_file') or (hit.get('metadata') or {}).get('source_file') or Path(self.config['knowledge_source']).name for hit in hits)))

from llm_clients import LLM,read_key
