"""Scoped, field-weighted BM25 retrieval; dense and cross-encoder scores are separate."""
import argparse,hashlib,json,math,re
from pathlib import Path
from collections import Counter
from rag_pipeline import ROOT,LABELS,read_rows,digest
from activity_normalization import NORMALIZATION_VERSION,normalize_activity_aliases

BM25_VERSION='bm25-fields-alias-scoped-v2'
FIELD_WEIGHTS={'title':5.0,'body':1.5,'queries':.6}
K1=1.5
B=.75
# These words describe a namespace already fixed by the activity filter. They
# are still retained, with a small weight, for broad questions without a topic.
SCOPED_COMMON_TERM_WEIGHT=.2
SCOPED_COMMON_TERMS={'双','11','12','活动','规则'}

def tokens(text):
    text=normalize_activity_aliases(text).lower()
    for a,b in [('七十','70'),('三百','300'),('五十','50')]:text=text.replace(a,b)
    result=[]
    for segment in re.findall(r'[\u4e00-\u9fff]+|[a-z0-9_]+',text):
        if segment.isascii():result.append(segment)
        elif len(segment)==1:result.append(segment)
        else:
            for n in (2,3):result.extend(segment[i:i+n] for i in range(len(segment)-n+1))
    return result

class Retriever:
    def __init__(self,path=ROOT/'data'/'chunks.enriched.jsonl',augmented=True,field_weights=None):
        self.rows=read_rows(path);self.augmented=bool(augmented)
        self.field_weights=dict(FIELD_WEIGHTS if field_weights is None else field_weights)
        if set(self.field_weights)!=set(FIELD_WEIGHTS) or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in self.field_weights.values()):
            raise ValueError('field_weights must contain nonnegative finite title/body/queries values')
        self.fields={name:[] for name in self.field_weights}
        self.lengths={name:[] for name in self.field_weights}
        # Aggregate diagnostic views are retained for local inspection. Search
        # uses per-field statistics after metadata filtering, never these globals.
        self.tf=[];self.df=Counter();self.length=[]
        sources={row['metadata']['source_path']:row['metadata']['source_sha256'] for row in self.rows}
        for name,expected in sources.items():
            source=Path(name)
            if not source.exists() or digest(source.read_bytes())!=expected:
                raise RuntimeError('Source is missing or changed; rebuild and validate the RAG data before serving it: '+source.name)
        for row in self.rows:
            meta=row['metadata'];raw=str(row.get('text') or row.get('contextual_text') or '')
            body=re.sub(r'^#{1,6}[^\n]*(?:\n|$)','',raw,flags=re.M).strip()
            title=str(meta.get('article_title') or '')
            questions=[];seen=set()
            if augmented:
                for question in row.get('queries',[]):
                    canonical=normalize_activity_aliases(question).strip().lower()
                    if canonical and canonical not in seen:questions.append(canonical);seen.add(canonical)
            field_terms={'title':Counter(tokens(title)),'body':Counter(tokens(body)),
                'queries':Counter({term:1 for question in questions for term in tokens(question)})}
            total=Counter()
            for name,terms in field_terms.items():
                self.fields[name].append(terms);self.lengths[name].append(sum(terms.values()));total.update(terms)
            self.tf.append(total);self.df.update(total.keys());self.length.append(sum(total.values()))
        self.avg=sum(self.length)/len(self.length) if self.length else 0
        self.settings=dict(version=BM25_VERSION,field_weights=dict(self.field_weights),k1=K1,b=B,
            activity_normalization_version=NORMALIZATION_VERSION,
            scoped_common_term_weight=SCOPED_COMMON_TERM_WEIGHT,scoped_common_terms=sorted(SCOPED_COMMON_TERMS),
            query_field_tf='binary_after_alias_normalization_and_question_deduplication',
            statistics='metadata_filtered_candidate_corpus',augmented=self.augmented)
        self.fingerprint=hashlib.sha256(json.dumps(dict(settings=self.settings,corpus_sha256=digest(Path(path).read_bytes())),sort_keys=True).encode()).hexdigest()
    def search(self,query,intent=None,top_k=5,activity_id=None,allow_general=False,document_id=None):
        if intent is not None and intent not in LABELS:raise ValueError('Unknown intent filter')
        if not isinstance(top_k,int) or isinstance(top_k,bool) or top_k<0:raise ValueError('top_k must be a nonnegative integer')
        if top_k==0:return []
        normalized=normalize_activity_aliases(query);q=tuple(sorted(set(tokens(normalized))));scored=[];indices=[]
        for i,row in enumerate(self.rows):
            if intent and intent not in row['metadata']['intent_modules']:continue
            meta=row['metadata'];activity=meta.get('activity_id')
            if document_id and meta.get('document_id')!=document_id:continue
            if activity_id=='__general__' and activity:continue
            if activity_id not in [None,'__general__'] and activity!=activity_id and not (allow_general and not activity):continue
            indices.append(i)
        if not indices or not q:return []
        n=len(indices);df=Counter();active_fields=[name for name,weight in self.field_weights.items() if weight>0]
        avg={name:sum(self.lengths[name][i] for i in indices)/n for name in self.field_weights}
        for i in indices:df.update(set().union(*(set(self.fields[name][i]) for name in active_fields)))
        scoped=activity_id not in [None,'__general__']
        for i in indices:
            row=self.rows[i];field_scores={name:0.0 for name in self.field_weights};matches={name:[] for name in self.field_weights}
            for term in q:
                idf=math.log(1+(n-df[term]+.5)/(df[term]+.5))
                term_weight=SCOPED_COMMON_TERM_WEIGHT if scoped and term in SCOPED_COMMON_TERMS else 1.0
                for name,weight in self.field_weights.items():
                    freq=self.fields[name][i][term]
                    if not freq or weight==0:continue
                    length_ratio=self.lengths[name][i]/avg[name] if avg[name] else 1
                    field_scores[name]+=weight*term_weight*idf*freq*(K1+1)/(freq+K1*(1-B+B*length_ratio))
                    matches[name].append(term)
            score=sum(field_scores[name] for name in sorted(field_scores))
            if score>0:scored.append((score,row,field_scores,matches))
        scored.sort(key=lambda x:(-x[0],x[1]['chunk_id']))
        return [dict(chunk_id=row['chunk_id'],article_number=row['metadata']['article_number'],
                article_title=row['metadata']['article_title'],score=round(score,6),
                primary_intent=row['metadata']['primary_intent'],intent_modules=row['metadata']['intent_modules'],
                score_raw=score,score_details=dict(algorithm=BM25_VERSION,normalized_query=normalized,
                    field_scores={k:round(v,9) for k,v in field_scores.items()},matched_terms={k:sorted(v) for k,v in matches.items()},
                    statistics_documents=n,activity_filter_applied=bool(activity_id),field_weights=dict(self.field_weights)),
                text=row['text'],answer_context=row['answer_context'],review_flags=row['metadata']['review_flags'],
                policy_authority=row['metadata']['policy_authority'],document_id=row['metadata']['document_id'],
                activity_id=row['metadata'].get('activity_id'),source_file=row['metadata']['source_file'],
                source_path=row['metadata']['source_path'],source_sha256=row['metadata']['source_sha256']) for score,row,field_scores,matches in scored[:top_k]]

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('query');p.add_argument('--intent',choices=list(LABELS));p.add_argument('--top-k',type=int,default=5)
    p.add_argument('--data',type=Path,default=ROOT/'data'/'chunks.enriched.jsonl');p.add_argument('--raw-only',action='store_true')
    p.add_argument('--activity-id');p.add_argument('--allow-general',action='store_true');p.add_argument('--document-id')
    a=p.parse_args();print(json.dumps(Retriever(a.data,not a.raw_only).search(a.query,a.intent,a.top_k,a.activity_id,a.allow_general,a.document_id),ensure_ascii=False,indent=2))
