"""Canonical Markdown -> recursive chunks -> LLM enrichment -> import-ready records.
Standard-library only. Source text is never rewritten by the pipeline.
"""
import argparse,bisect,hashlib,json,re,sys,unicodedata
from collections import Counter
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parent
LABELS={'refund_progress':'退款进度','return_consult':'退换货咨询','logistics':'物流查询','promo_1111':'活动优惠','transfer_human':'转人工','chitchat':'闲聊与问候'}
TZ=timezone(timedelta(hours=8))
CHAPTER=re.compile(r'^##\s+第([一二三四五六七八九十百零]+)章\s+(.+)$',re.M)
ARTICLE=re.compile(r'^###\s+第([一二三四五六七八九十百零0-9]+)条\s+(.+)$',re.M)

def digest(data):return hashlib.sha256(data).hexdigest()
def text_hash(text):return digest(text.encode('utf-8'))
def dump(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def write_rows(path,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),encoding='utf-8')
def read_rows(path):return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
def normalize(text):return ''.join(c for c in unicodedata.normalize('NFKC',text).lower() if c.isalnum())
def chinese_number(text):
    if text.isdigit():return int(text)
    nums={c:i for i,c in enumerate('零一二三四五六七八九')}
    if '十' in text:
        left,right=text.split('十',1)
        return (nums[left] if left else 1)*10+(nums[right] if right else 0)
    return nums[text]

def structured_facts(number,content):
    """Extract only facts actually present in this chunk; never reuse old values."""
    facts={};digits=r'([零一二三四五六七八九十0-9]+)'
    if number==8:
        match=re.search(r'自收到退回商品之日起'+digits+r'日内返还',content)
        if match:facts.update(refund_after_return_days=chinese_number(match.group(1)),refund_start_event='收到退回商品')
        match=re.search(r'符合'+digits+r'日无理由退货条件',content)
        if match:facts['return_eligibility_days']=chinese_number(match.group(1))
    if number==9:
        match=re.search(r'银行卡退款通常可参考'+digits+r'至'+digits+r'个工作日',content)
        if match:facts.update(bank_posting_reference_workdays_min=chinese_number(match.group(1)),bank_posting_reference_workdays_max=chinese_number(match.group(2)),guaranteed_arrival=False)
    if number==12:
        match=re.search(r'自签收次日起'+digits+r'个自然日内',content)
        if match:facts.update(return_request_days=chinese_number(match.group(1)),unit='自然日',start_event='签收次日')
    if number==31:
        match=re.search(r'活动时间为(\d{4})年(\d{1,2})月(\d{1,2})日(\d{2}):(\d{2})至(\d{4})年(\d{1,2})月(\d{1,2})日(\d{2}):(\d{2})',content)
        if match:
            values=list(map(int,match.groups()))
            facts.update(campaign_start=datetime(*values[:5],tzinfo=TZ).isoformat(timespec='seconds'),campaign_end_minute=datetime(*values[5:],tzinfo=TZ).isoformat(timespec='minutes'))
    if number==33:
        match=re.search(r'每满(\d+)元减(\d+)元',content)
        if match:facts.update(threshold_cny=int(match.group(1)),discount_cny=int(match.group(2)),repeatable=True)
    return facts

def recursive_spans(text,max_length=500,overlap=60,separators=None):
    """Exact contiguous spans; recursively descend only for oversized segments.
    Separators stay at the end of their segment. Overlap prefers complete units;
    it is a target upper bound, not padding inserted into short articles.
    """
    separators=separators or ['\n\n','\n','。','！','？','；','，',' ','']
    if max_length<=0 or not 0<=overlap<max_length:raise ValueError('invalid chunk length or overlap')
    if not text:return []
    def units(start,end,level):
        if end-start<=max_length:return [(start,end)]
        sep=separators[level] if level<len(separators) else ''
        if not sep:return [(i,min(i+1,end)) for i in range(start,end)]
        parts=[];cursor=start
        for match in re.finditer(re.escape(sep),text[start:end]):
            cut=start+match.end()
            if cut>cursor:parts.append((cursor,cut));cursor=cut
        if cursor<end:parts.append((cursor,end))
        if len(parts)<=1:return units(start,end,level+1)
        result=[]
        for a,b in parts:result.extend(units(a,b,level+1))
        return result
    leaves=units(0,len(text),0)
    windows=[];active=[]
    for leaf in leaves:
        if active and leaf[1]-active[0][0]>max_length:
            windows.append((active[0][0],active[-1][1]))
            suffix=[]
            for unit in reversed(active):
                if active[-1][1]-unit[0]>overlap:break
                suffix.insert(0,unit)
            active=suffix
            while active and leaf[1]-active[0][0]>max_length:active.pop(0)
        active.append(leaf)
    if active:windows.append((active[0][0],active[-1][1]))
    if any(b-a>max_length for a,b in windows):raise AssertionError('oversized chunk')
    return windows

def extract_chunks(source_path,config):
    path=Path(source_path);raw=path.read_bytes()
    # Offsets refer to BOM-free Unicode text with LF line endings.
    text=raw.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')
    chapters=list(CHAPTER.finditer(text));articles=list(ARTICLE.finditer(text))
    if not chapters or not articles:raise ValueError('Expected Markdown chapter/article headings')
    positions=[m.start() for m in chapters]
    title_match=re.search(r'^#\s+(.+)$',text,re.M)
    title=title_match.group(1) if title_match else path.stem
    campaign=structured_facts(31,text)
    chunks=[];seen=set()
    for i,article in enumerate(articles):
        number=chinese_number(article.group(1))
        if number in seen:raise ValueError('Duplicate article number')
        seen.add(number)
        ci=bisect.bisect_right(positions,article.start())-1
        if ci<0:raise ValueError('Article without chapter')
        chapter=chapters[ci]
        end=articles[i+1].start() if i+1<len(articles) else len(text)
        if ci+1<len(chapters):end=min(end,chapters[ci+1].start())
        while end>article.start() and text[end-1].isspace():end-=1
        block=text[article.start():end]
        windows=recursive_spans(block,config['chunk_size'],config['chunk_overlap'],config['separators'])
        for pi,(a,b) in enumerate(windows,1):
            start=article.start()+a;stop=article.start()+b;content=text[start:stop]
            content_hash=text_hash(content)
            chunk_id=f'{config["document_id"]}-a{number:03d}-p{pi:02d}-{content_hash[:10]}'
            context=f'{title}\n第{chapter.group(1)}章 {chapter.group(2)}\n{content}'
            facts=structured_facts(number,content)
            if config.get('activity_id'):
                # Campaign-only documents need not use the primary book's
                # article 31/33 numbering for dates and cross-shop reductions.
                facts.update(structured_facts(31,content))
                facts.update(structured_facts(33,content))
            metadata=dict(document_id=config['document_id'],document_title=title,source_path=str(path.resolve()),
                source_file=path.name,source_sha256=digest(raw),normalized_source_sha256=text_hash(text),
                chunk_sha256=content_hash,chapter_number=chinese_number(chapter.group(1)),chapter_title=chapter.group(2),
                article_number=number,article_title=article.group(2),piece_index=pi,pieces_in_article=len(windows),
                char_start=start,char_end_exclusive=stop,line_start=text.count('\n',0,start)+1,line_end=text.count('\n',0,stop-1)+1,
                offset_basis='BOM-free LF-normalized Unicode text',characters=len(content),knowledge_year=config['knowledge_year'],
                policy_authority=config['policy_authority'],requires_live_order_lookup=False,
                structured_facts=facts,review_flags=[])
            if number==14 and '法定七十日' in content:
                metadata['review_flags'].append('原文仍含“法定七十日”；用户已确认七十日为平台额外承诺，不应据此宣称真实法定期限')
            activity_articles=config.get('activity_article_numbers',list(range(31,41)))
            if number in activity_articles and campaign:
                start=datetime.fromisoformat(campaign['campaign_start']);end=datetime.fromisoformat(campaign['campaign_end_minute'])+timedelta(minutes=1)
                now=datetime.now(TZ)
                metadata.update(activity_year=start.year,activity_id=config.get('activity_id',f'double11_{start.year}'),temporal_scope=config.get('temporal_scope',f'campaign_{start.year}'),
                                campaign_status_on_build='upcoming' if now<start else ('active' if now<end else 'ended'),campaign_end=campaign['campaign_end_minute'])
                if config.get('activity_id'):
                    metadata.update(document_type=config.get('document_type','campaign'),activity_label=config.get('activity_label'),
                        campaign_start=campaign['campaign_start'],event_timezone=config.get('event_timezone','Asia/Shanghai'),
                        campaign_end_exclusive=end.isoformat(timespec='seconds'),
                        campaign_period_applies_to='overall_event; individual benefits follow their own rules')
            chunks.append(dict(chunk_id=chunk_id,text=content,contextual_text=context,metadata=metadata))
    return raw,text,chunks

def query_count_for(row,config):
    return config.get('query_count_overrides',{}).get(row['chunk_id'],config['queries_per_chunk'])

def split(config_path=ROOT/'config.json',output=None):
    config=json.loads(Path(config_path).read_text(encoding='utf-8'))
    if config.get('datasets'):
        from merge_datasets import split_merged
        return split_merged(config_path,output)
    out=Path(output or ROOT/'data');out.mkdir(parents=True,exist_ok=True)
    raw,text,chunks=extract_chunks(config['source_path'],config)
    (out/'source_snapshot.md').write_bytes(raw)
    write_rows(out/'chunks.raw.jsonl',chunks)
    tasks=[]
    prompt_path=Path(config['enrichment_prompt_path']) if config.get('enrichment_prompt_path') else ROOT/'prompts'/'enrich_chunk.md'
    if not prompt_path.is_absolute():prompt_path=Path(config_path).resolve().parent/prompt_path
    prompt=prompt_path.read_text(encoding='utf-8')
    for row in chunks:
        tasks.append(dict(chunk_id=row['chunk_id'],chunk_sha256=row['metadata']['chunk_sha256'],
                          required_query_count=query_count_for(row,config),
                          prompt=prompt+'\n\n'+json.dumps(dict(**row,required_query_count=query_count_for(row,config)),ensure_ascii=False)))
    write_rows(out/'llm_tasks.jsonl',tasks)
    dump(out/'split_manifest.json',dict(source_sha256=digest(raw),source_bytes=len(raw),normalized_characters=len(text),
         articles=len({c['metadata']['article_number'] for c in chunks}),chunks=len(chunks),
         min_chunk_chars=min(c['metadata']['characters'] for c in chunks),max_chunk_chars=max(c['metadata']['characters'] for c in chunks),
         config=config,split_algorithm='Markdown structural recursion + Chinese recursive character splitting',
         separators=config['separators'],overlap_applies='within the same article only; complete short articles have no overlap'))
    return chunks

def validate_response(row,response,query_count=6):
    if response.get('chunk_id')!=row['chunk_id'] or response.get('chunk_sha256')!=row['metadata']['chunk_sha256']:
        raise ValueError('LLM response is for a different or stale chunk')
    modules=response.get('intent_modules',[]);primary=response.get('primary_intent')
    if not modules or len(modules)!=len(set(modules)) or not set(modules)<=set(LABELS):raise ValueError('invalid intent modules')
    if primary is not None and primary not in modules:raise ValueError('primary intent missing from modules')
    queries=response.get('queries',[])
    if len(queries)!=query_count or any(not isinstance(q,str) or not q.strip() or len(q)>160 for q in queries):raise ValueError('invalid query list')
    if len({normalize(q) for q in queries})!=query_count:raise ValueError('duplicate normalized queries')
    if not isinstance(response.get('keywords'),list) or not response['keywords']:raise ValueError('keywords required')

def build(config_path=ROOT/'config.json',output=None,responses=None):
    config=json.loads(Path(config_path).read_text(encoding='utf-8'));out=Path(output or ROOT/'data')
    if config.get('datasets'):
        if responses is not None:raise ValueError('Multi-document build uses each dataset enrichment file; update document datasets first')
        from merge_datasets import build_merged
        return build_merged(config_path,output)
    chunks=split(config_path,out)
    response_path=Path(responses or ROOT/'enrichments.llm.jsonl')
    answers=read_rows(response_path)
    lookup={a['chunk_id']:a for a in answers}
    if len(lookup)!=len(answers) or set(lookup)!={c['chunk_id'] for c in chunks}:raise ValueError('Missing/extra/duplicate LLM enrichments; run enrichment again')
    enriched=[];query_rows=[];embedding_rows=[];all_queries=set()
    for row in chunks:
        response=lookup[row['chunk_id']];validate_response(row,response,query_count_for(row,config))
        modules=response['intent_modules'];primary=response['primary_intent']
        row['metadata'].update(primary_intent=primary,intent_modules=modules,intent_module_names=[LABELS[m] for m in modules],
            module_scope=('shared' if len(modules)>=5 else 'multi') if primary is None else ('single' if len(modules)==1 else 'multi'),
            keywords=response['keywords'],requires_live_order_lookup=response.get('requires_live_order_lookup',False),
            system_actions=response.get('system_actions',['route']),
            annotation_basis='LLM content-level annotation; not inherited blindly from chapter',
            generation=response['generation'])
        row['queries']=response['queries']
        row['search_text']=row['contextual_text']+'\n检索问法：\n'+'\n'.join(row['queries'])
        # Questions improve retrieval only; answer context must use original text.
        row['answer_context']=row['contextual_text']
        enriched.append(row)
        flatmeta={k:row['metadata'][k] for k in ['document_id','article_number','article_title','knowledge_year','policy_authority']}
        flatmeta.update(parent_chunk_id=row['chunk_id'],**{'intent_'+m:1 if m in modules else 0 for m in LABELS})
        if config.get('activity_id'):
            flatmeta.update({k:row['metadata'][k] for k in ['activity_id','activity_label','temporal_scope',
                'campaign_start','campaign_end','campaign_end_exclusive','source_file','source_sha256']})
        embedding_rows.append(dict(id=row['chunk_id']+'-content',parent_chunk_id=row['chunk_id'],record_type='content',
                                   embedding_text=row['contextual_text'],metadata=flatmeta))
        for qi,query in enumerate(row['queries'],1):
            key=normalize(query)
            if key in all_queries:raise ValueError('Global duplicate query: '+query)
            all_queries.add(key)
            qid=row['chunk_id']+f'-q{qi:02d}'
            query_record=dict(query_id=qid,query=query,parent_chunk_id=row['chunk_id'],intent_modules=modules,
                              article_number=row['metadata']['article_number'])
            if config.get('activity_id'):
                query_record.update(document_id=row['metadata']['document_id'],activity_id=row['metadata']['activity_id'],
                    source_file=row['metadata']['source_file'],source_sha256=row['metadata']['source_sha256'])
            query_rows.append(query_record)
            embedding_rows.append(dict(id=qid,parent_chunk_id=row['chunk_id'],record_type='synthetic_query',embedding_text=query,metadata=flatmeta))
    if digest(Path(config['source_path']).read_bytes())!=chunks[0]['metadata']['source_sha256']:raise ValueError('Source changed during build')
    write_rows(out/'chunks.enriched.jsonl',enriched)
    dump(out/'chunks.enriched.json',enriched)
    write_rows(out/'queries.jsonl',query_rows)
    write_rows(out/'embedding_records.jsonl',embedding_rows)
    for intent in LABELS:write_rows(out/'by_intent'/f'{intent}.jsonl',[r for r in enriched if intent in r['metadata']['intent_modules']])
    primary_counts=Counter(r['metadata']['primary_intent'] or r['metadata']['module_scope'] for r in enriched)
    coverage=Counter(m for r in enriched for m in r['metadata']['intent_modules'])
    review=['# Chunk与意图检查表','', '| 条款 | chunk ID | 主意图 | 可检索模块 | 字符数 | 反推query数 |','|---|---|---|---|---:|---:|']
    for r in enriched:
        m=r['metadata'];review.append(f'| 第{m["article_number"]}条 {m["article_title"]} | {r["chunk_id"]} | {m["primary_intent"] or m["module_scope"]} | '+', '.join(m['intent_modules'])+f' | {len(r["text"])} | {len(r["queries"])} |')
    (out/'chunk_review.md').write_text('\n'.join(review)+'\n',encoding='utf-8')
    manifest=dict(built_at=datetime.now(TZ).isoformat(timespec='seconds'),source_path=config['source_path'],
       source_sha256=chunks[0]['metadata']['source_sha256'],chunks=len(enriched),articles=len({r['metadata']['article_number'] for r in enriched}),
       synthetic_queries=len(query_rows),embedding_records=len(embedding_rows),primary_intent_counts=dict(primary_counts),
       searchable_module_counts=dict(coverage),review_flags=[{'chunk_id':r['chunk_id'],'flags':r['metadata']['review_flags']} for r in enriched if r['metadata']['review_flags']],
       llm_response_sha256=digest(response_path.read_bytes()),split_config=config,
       embedding_status='not_run; texts and parent links prepared',vector_database_status='not_created',
       source_modified_by_pipeline=False,query_generators=sorted({r['metadata']['generation']['method'] for r in enriched}),
       external_api_used_for_any_enrichment=any(r['metadata']['generation'].get('external_api_called',False) for r in enriched))
    dump(out/'build_manifest.json',manifest)
    return manifest

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['split','build'])
    parser.add_argument('--config',type=Path,default=ROOT/'config.json');parser.add_argument('--output',type=Path)
    parser.add_argument('--responses',type=Path)
    args=parser.parse_args()
    result=split(args.config,args.output) if args.command=='split' else build(args.config,args.output,args.responses)
    print(json.dumps({'chunks':len(result)} if isinstance(result,list) else result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
