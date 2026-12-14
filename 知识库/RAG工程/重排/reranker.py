"""Local, pinned BGE query-to-original-rule cross-encoder. No network loading."""
import copy
import hashlib
import json
import math
import re
import time
from pathlib import Path

IMPLEMENTATION_VERSION='bge_rule_cross_encoder_v3'


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def factual_descriptor(candidate,format_version='activity_factual_summary_rule_text_v3'):
    """Query-independent descriptions supported by each published rule.

    These are document features, not topic-specific score additions. Article
    numbers, gold labels, model scores and customer wording are never read.
    """
    meta=candidate.get('metadata') or {};title=candidate.get('article_title') or meta.get('article_title') or ''
    body=re.sub(r'^\s*#{1,6}\s*[^\n]*(?:\n+|$)','',str(candidate.get('text') or ''),count=1).strip()
    if not meta.get('activity_id'):return '',title,body
    amount=re.search(r'每满\d+元减\d+元',body)
    if '跨店满减' in title and amount and all(word in body for word in ['参加','计入门槛','实际减免','结算']):
        return '活动优惠玩法：跨店满减',f'该优惠活动提供跨店满减；{amount.group()}。本条说明参与商品、金额门槛及实际减免的确认方式。',body
    if '优惠券使用' in title and all(word in body for word in ['商品优惠券','运费券','店铺','金额门槛','有效期','身份条件']):
        if format_version=='activity_factual_summary_rule_text_v2':
            return '优惠方式的使用条件：优惠券','商品优惠券抵减适用商品金额，运费券抵减运费；使用要符合商品、店铺、金额门槛、有效期和身份条件。此条说明使用规则，不说明发券面额或发放情况。',body
        if '不兑换现金' in body:
            return '优惠券使用限制','优惠券的使用限制包括适用商品与店铺、金额门槛、有效期和身份条件。商品优惠券不能兑换现金，只抵减适用商品金额；运费券按其适用范围抵减运费。此条不描述优惠券的发放安排。',body
        return '',title,body
    if '优惠叠加' in title and all(word in body for word in ['优惠券','跨店满减','红包','支付优惠','互斥','结算']):
        return '优惠活动组合使用：叠加限制','本条说明优惠券、跨店满减、红包和支付优惠能否同时使用，以及互斥条件和结算结果的约束。',body
    if '活动时间' in title and all(word in body for word in ['活动时间','限时专场','优惠券','权益','生效时间','使用期限']):
        return '活动起止日期和权益期限','本条说明整场活动从何时开始、何时结束，以及限时专场、优惠券和其他权益的生效时间及使用期限。',body
    if '适用范围' in title and all(word in body for word in ['中国大陆','跨境','虚拟','特殊商品']):
        return '规则适用地区和商品类型','本条说明平台规则适用的地区与商品类型，并说明跨境商品、虚拟商品和特殊商品的专门规则。',body
    if '参与商品' in title and all(word in body for word in ['活动标识','参与条件','不代表','全部促销玩法']):
        return '商品参加活动的资格与标识','本条说明如何按商品活动标识和参与条件判断商品是否参加活动；活动期间不代表商品自动参加全部促销玩法。',body
    return '',title,body


def document_text(candidate,format_version='activity_factual_summary_rule_text_v3'):
    """Exclude synthetic questions and engineering provenance from scoring."""
    meta=candidate.get('metadata') or {}
    activity=meta.get('activity_label') or candidate.get('activity_label') or ''
    title=candidate.get('article_title') or meta.get('article_title') or ''
    if format_version=='activity_title_rule_text_v1' or not meta.get('activity_id'):
        return '\n'.join(value for value in [activity,title,str(candidate.get('text') or '')] if value)
    if format_version not in {'activity_factual_summary_rule_text_v2','activity_factual_summary_rule_text_v3'}:raise ValueError('Unsupported reranker document format')
    category,summary,body=factual_descriptor(candidate,format_version)
    return f'{activity}，{category or title}。{summary}\n{body}'


class LocalBGEreranker:
    def __init__(self,config_path):
        self.config_path=Path(config_path).resolve()
        self.config=json.loads(self.config_path.read_text(encoding='utf-8'))
        if self.config.get('enabled') is not True:raise ValueError('BGE reranker is required by this retrieval version')
        if self.config.get('model_id')!='BAAI/bge-reranker-base':raise ValueError('Unexpected reranker model')
        self.model_dir=self.resolve(self.config['local_model_path'])
        self.manifest_path=self.resolve(self.config['manifest_path'])
        self.manifest=json.loads(self.manifest_path.read_text(encoding='utf-8'))
        if self.manifest.get('model_id')!=self.config['model_id'] or not self.manifest.get('revision'):
            raise ValueError('Missing immutable reranker model provenance')
        files=self.manifest.get('files') or {}
        if 'model.safetensors' not in files:raise ValueError('A pinned safetensors reranker is required')
        for name,expected in files.items():
            path=(self.model_dir/name).resolve()
            if not path.is_relative_to(self.model_dir):raise ValueError('Unsafe model manifest path')
            if not path.is_file() or sha(path)!=expected:raise ValueError('Reranker checksum mismatch: '+name)
        if not 1<=int(self.config['candidate_limit'])<=50 or not 1<=int(self.config['top_k'])<=int(self.config['candidate_limit']):
            raise ValueError('Invalid candidate/top-k settings')
        self.config_sha=sha(self.config_path);self.manifest_sha=sha(self.manifest_path)
        self.fingerprint=hashlib.sha256(json.dumps(dict(implementation=IMPLEMENTATION_VERSION,
            implementation_sha=sha(Path(__file__)),configuration=self.config,model=self.manifest),sort_keys=True).encode()).hexdigest()
        import torch
        from transformers import AutoModelForSequenceClassification,AutoTokenizer
        self.torch=torch
        if self.config.get('device','cpu')!='cpu':raise ValueError('This workstation release is validated for CPU inference')
        torch.set_num_threads(int(self.config.get('cpu_threads',4)))
        self.tokenizer=AutoTokenizer.from_pretrained(str(self.model_dir),local_files_only=True,trust_remote_code=False,use_fast=True)
        self.model=AutoModelForSequenceClassification.from_pretrained(str(self.model_dir),local_files_only=True,
            trust_remote_code=False,use_safetensors=True).to('cpu').eval()
        if int(self.model.config.num_labels)!=1:raise ValueError('Expected a single BGE relevance logit')
        self.rank('模型预热',[dict(parent_chunk_id='warmup',article_title='模型预热',text='规则相关性模型预热。',fusion_rank=1)])

    def resolve(self,value):
        path=Path(value)
        return (self.config_path.parent/path).resolve() if not path.is_absolute() else path.resolve()

    def check_fresh(self):
        if sha(self.config_path)!=self.config_sha or sha(self.manifest_path)!=self.manifest_sha:
            raise RuntimeError('Reranker configuration/model manifest changed; reload the service')

    def status(self):
        return dict(model_id=self.config['model_id'],revision=self.manifest['revision'],fingerprint=self.fingerprint,
            implementation=IMPLEMENTATION_VERSION,device='cpu',batch_size=self.config['batch_size'],max_length=self.config['max_length'],
            input='normalized_customer_query + scoped_domain_context; query_independent_rule_summary + original_rule_text',
            document_format=self.config['document_format_version'],query_context_version=self.config.get('query_context_version','none'),
            score_semantics=self.config['score_semantics'],minimum_relevance_logit=self.config['minimum_relevance_logit'])

    def rank(self,query,candidates):
        started=time.perf_counter();self.check_fresh()
        ranked=[];batch_size=int(self.config['batch_size'])
        activities={(row.get('metadata') or {}).get('activity_id') for row in candidates}
        activity_context=bool(candidates) and len(activities)==1 and all(isinstance(value,str) and value.strip() for value in activities)
        prefix=self.config.get('activity_query_prefix','') if activity_context else ''
        rerank_query=prefix+query
        for offset in range(0,len(candidates),batch_size):
            batch=candidates[offset:offset+batch_size]
            pairs=[[rerank_query,document_text(row,self.config['document_format_version'])] for row in batch]
            encoded=self.tokenizer(pairs,padding=True,truncation=True,max_length=int(self.config['max_length']),return_tensors='pt')
            with self.torch.inference_mode():logits=self.model(**encoded).logits.view(-1).float().cpu().tolist()
            if len(logits)!=len(batch) or not all(math.isfinite(value) for value in logits):raise RuntimeError('Invalid BGE relevance output')
            for row,logit in zip(batch,logits):
                value=copy.deepcopy(row);value['rerank_logit']=float(logit)
                value['rerank_score']=1/(1+math.exp(-max(-60,min(60,float(logit)))))
                ranked.append(value)
        ranked.sort(key=lambda row:(-row['rerank_logit'],row.get('fusion_rank',10**6),str(row['parent_chunk_id'])))
        for position,row in enumerate(ranked,1):row['rerank_rank']=position
        return ranked,dict(**self.status(),elapsed_ms=round((time.perf_counter()-started)*1000,3),pairs=len(ranked),
            ranking_score='rerank_logit',synthetic_queries_in_document=False,rerank_query=rerank_query,
            activity_context_applied=activity_context)
