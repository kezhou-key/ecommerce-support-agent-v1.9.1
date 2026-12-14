"""Audit coverage, exact provenance, query/parent integrity and metadata."""
import io,json,unittest
from pathlib import Path
from collections import Counter
from rag_pipeline import ROOT,LABELS,read_rows,digest,extract_chunks,validate_response,query_count_for
from search import Retriever

def validate():
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
    source=Path(cfg['source_path']);raw,normalized,chunks=extract_chunks(source,cfg)
    source_texts={str(source.resolve()):normalized};source_hashes={str(source.resolve()):digest(raw)}
    if cfg.get('datasets'):
        from merge_datasets import load_documents
        _,documents=load_documents(ROOT/'config.json')
        chunks=[r for d in documents for r in d['raw']]
        source_texts={d['path']:Path(d['path']).read_text(encoding='utf-8-sig').replace('\r\n','\n').replace('\r','\n') for d in documents}
        source_hashes={d['path']:d['sha256'] for d in documents}
    rows=read_rows(ROOT/'data'/'chunks.enriched.jsonl')
    responses=read_rows(ROOT/'enrichments.llm.jsonl')
    queries=read_rows(ROOT/'data'/'queries.jsonl');embeddings=read_rows(ROOT/'data'/'embedding_records.jsonl')
    assert raw==(ROOT/'data'/'source_snapshot.md').read_bytes()
    assert {r['chunk_id'] for r in rows}=={r['chunk_id'] for r in chunks}
    response_map={r['chunk_id']:r for r in responses}
    by_id={r['chunk_id']:r for r in rows}
    for row in rows:
        m=row['metadata'];assert m['source_sha256']==source_hashes[m['source_path']]
        assert row['text']==source_texts[m['source_path']][m['char_start']:m['char_end_exclusive']]
        assert len(row['text'])<=cfg['chunk_size']
        validate_response(row,response_map[row['chunk_id']],query_count_for(row,cfg))
        assert row['queries']==response_map[row['chunk_id']]['queries']
        assert '检索问法：' not in row['answer_context']
    assert len(queries)==sum(query_count_for(row,cfg) for row in rows)
    assert len(embeddings)==len(rows)+len(queries)
    for record in embeddings:assert record['parent_chunk_id'] in by_id
    assert set(m for row in rows for m in row['metadata']['intent_modules'])==set(LABELS)
    article_rows={row['metadata']['article_number']:row for row in rows if row['metadata']['document_id']==cfg['document_id']}
    assert article_rows[8]['metadata']['structured_facts']['refund_after_return_days']==70
    assert article_rows[12]['metadata']['structured_facts']['return_request_days']==70
    assert article_rows[11]['metadata']['primary_intent']=='return_consult'
    assert article_rows[36]['metadata']['primary_intent']=='return_consult'
    assert 'refund_progress' in article_rows[39]['metadata']['intent_modules']
    # Fresh constructed smoke cases, not an independent acceptance set or vector benchmark.
    cases=[
        ('钱审核完但还没打出来是同一回事吗','refund_progress',[4]),
        ('用卡和平台余额混着付款，退钱分开看吗','refund_progress',[6]),
        ('仓库完好收回货物之后的退款处理期从哪天起算','refund_progress',[8]),
        ('退货资格的七十天要算自然天还是上班日','return_consult',[12]),
        ('外包装拆了只检查商品功能能不能退','return_consult',[13]),
        ('两份售后能合装一个纸箱寄回去吗','return_consult',[21]),
        ('已经预约取件的退款单想改理由','return_consult',[11]),
        ('只有电子面单但快递没揽到货算发出了吗','logistics',[25]),
        ('快递被标成已签收了但我没拿到','logistics',[29]),
        ('投递柜放不下申请换成驿站收件','logistics',[28]),
        ('这个活动每三百元能抵多少','promo_1111',[33]),
        ('商品退了后券回来了还能重新延长使用期吗','return_consult',[36]),
        ('已经同意补差了款项是退钱包还是银行','refund_progress',[39,7]),
        ('你家这个商品质量实在差，怎么对待顾客的','transfer_human',[43]),
        ('换给我的新货应该查哪个快递单','logistics',[26]),
        ('只是问问你是不是自动客服','chitchat',[46])]
    retriever=Retriever();smoke=[]
    for query,intent,gold in cases:
        result=retriever.search(query,intent,3,document_id=cfg['document_id']);returned=[r['article_number'] for r in result]
        smoke.append(dict(query=query,intent=intent,expected_articles=gold,top3_articles=returned,hit=any(n in gold for n in returned)))
    stats=json.loads((ROOT/'data'/'split_manifest.json').read_text(encoding='utf-8'))
    from test_pipeline import PipelineTests
    unit_result=unittest.TextTestRunner(stream=io.StringIO()).run(unittest.defaultTestLoader.loadTestsFromTestCase(PipelineTests))
    assert unit_result.wasSuccessful(), 'Unit tests failed'
    report=dict(source_sha256=digest(raw),source_unchanged=True,documents=len(source_texts),sources=source_hashes,
        articles=len({(r['metadata']['document_id'],r['metadata']['article_number']) for r in rows}),chunks=len(rows),
        synthetic_queries=len(queries),embedding_records=len(embeddings),intent_modules=list(LABELS),
        min_chunk_characters=stats['min_chunk_chars'],max_chunk_characters=stats['max_chunk_chars'],
        structural_checks='PASS',unit_tests=f'{unit_result.testsRun} tests passed',
        bm25_smoke_cases=len(smoke),bm25_smoke_top3_hits=sum(r['hit'] for r in smoke),
        smoke_limitation='Constructed legacy document-scoped plumbing checks; not independent acceptance or dense-vector retrieval evaluation',
        embedding_status='not_evaluated_by_structure_validator',embedding_validation_report='向量化/data/vector_validation.json',
        review_flags=[r['metadata']['review_flags'] for r in rows if r['metadata']['review_flags']])
    (ROOT/'data'/'validation_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'data'/'retrieval_smoke.json').write_text(json.dumps(smoke,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    preview=['# RAG切分和增强预览','',f'{len(source_texts)}份文档，{len(rows)}个chunk，{len(queries)}条LLM反推query。原文不改写；各活动规则按文档及activity_id区分。','']
    for row in rows:
        m=row['metadata'];preview += [f'## {m["source_file"]} · 第{m["article_number"]}条 {m["article_title"]}','',
            f'chunk_id：`{row["chunk_id"]}`','',f'主意图：`{m["primary_intent"] or "null"}`；范围：`{m["module_scope"]}`；模块：'+', '.join(m['intent_modules']),'',
            f'原文第{m["line_start"]}至{m["line_end"]}行，字符范围[{m["char_start"]}, {m["char_end_exclusive"]})。','',
            '### 原文','',row['text'],'','### 反推query','']
        preview += [f'{i}. {q}' for i,q in enumerate(row['queries'],1)]
        preview+=['']
    (ROOT/'data'/'chunks_preview.md').write_text('\n'.join(preview),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report
if __name__=='__main__':validate()
