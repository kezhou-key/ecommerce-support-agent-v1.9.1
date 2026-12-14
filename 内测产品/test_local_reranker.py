"""Local-model loading safety and query/original-rule scoring contracts."""
import contextlib
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

APP=Path(__file__).resolve().parent
MODULE=APP.parent/'RAG工程/重排/reranker.py'
if not MODULE.is_file():
    MODULE=APP/Path(json.loads((APP/'config.json').read_text(encoding='utf-8'))['rag_root'])/'重排/reranker.py'
spec=importlib.util.spec_from_file_location('controlled_local_reranker',MODULE)
reranker=importlib.util.module_from_spec(spec);spec.loader.exec_module(reranker)


class LocalRerankerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='bge-reranker-contract-');self.root=Path(self.temp.name)
        model=self.root/'models/bge-reranker-base';model.mkdir(parents=True)
        (model/'model.safetensors').write_bytes(b'controlled-test-weights-not-a-real-model')
        manifest=dict(model_id='BAAI/bge-reranker-base',revision='pinned-test-revision',files={
            'model.safetensors':hashlib.sha256((model/'model.safetensors').read_bytes()).hexdigest()})
        (model/'model_manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        self.config=dict(enabled=True,model_id=manifest['model_id'],local_model_path='models/bge-reranker-base',
            manifest_path='models/bge-reranker-base/model_manifest.json',device='cpu',cpu_threads=1,batch_size=2,
            max_length=512,candidate_limit=10,top_k=3,rrf_k=60,dense_weight=.75,bm25_weight=.25,
            minimum_relevance_logit=None,document_format_version='activity_title_rule_text_v1',
            score_semantics='raw_logit_for_ranking; sigmoid_is_not_calibrated_probability')
        self.config_path=self.root/'reranker_config.json';self.save_config()
        self.pairs=[]
        def tokenize(pairs,**kwargs):self.pairs.extend(pairs);return dict(pairs=pairs)
        self.tokenizer=Mock(side_effect=tokenize)
        def forward(**kwargs):
            values=[3 if '满减' in pair[1] else -2 for pair in kwargs['pairs']]
            tensor=SimpleNamespace(view=lambda *args:SimpleNamespace(float=lambda:SimpleNamespace(cpu=lambda:SimpleNamespace(tolist=lambda:values))))
            return SimpleNamespace(logits=tensor)
        self.model=Mock(side_effect=forward);self.model.config=SimpleNamespace(num_labels=1)
        self.model.to=Mock(return_value=self.model);self.model.eval=Mock(return_value=self.model)
        self.tokenizer_loader=Mock(return_value=self.tokenizer);self.model_loader=Mock(return_value=self.model)
        modules={'torch':SimpleNamespace(set_num_threads=Mock(),inference_mode=contextlib.nullcontext),
            'transformers':SimpleNamespace(AutoTokenizer=SimpleNamespace(from_pretrained=self.tokenizer_loader),
                AutoModelForSequenceClassification=SimpleNamespace(from_pretrained=self.model_loader))}
        self.mock_modules=patch.dict('sys.modules',modules);self.mock_modules.start()
    def tearDown(self):self.mock_modules.stop();self.temp.cleanup()
    def save_config(self):self.config_path.write_text(json.dumps(self.config),encoding='utf-8')

    def test_local_only_safe_model_loading_and_manifest_pinning(self):
        scorer=reranker.LocalBGEreranker(self.config_path)
        self.assertTrue(self.model_loader.call_args.kwargs['local_files_only'])
        self.assertFalse(self.model_loader.call_args.kwargs['trust_remote_code'])
        self.assertTrue(self.model_loader.call_args.kwargs['use_safetensors'])
        self.assertTrue(self.tokenizer_loader.call_args.kwargs['local_files_only'])
        self.assertEqual(scorer.status()['revision'],'pinned-test-revision')

    def test_original_rule_text_decides_order_without_synthetic_questions(self):
        scorer=reranker.LocalBGEreranker(self.config_path);self.pairs.clear()
        rows=[dict(parent_chunk_id='scope',fusion_rank=1,article_title='适用范围',text='适用大陆实物商品。',
                   metadata=dict(activity_label='双12'),queries=['双12有哪些活动']),
              dict(parent_chunk_id='discount',fusion_rank=5,article_title='跨店满减',text='每满300减200。',
                   matched_query='some synthetic discovery question',metadata=dict(activity_label='双12',source_path='private-path'))]
        ranked,meta=scorer.rank('双12有哪些活动',rows)
        self.assertEqual([row['parent_chunk_id'] for row in ranked],['discount','scope'])
        self.assertEqual(ranked[0]['fusion_rank'],5);self.assertEqual(ranked[0]['rerank_rank'],1)
        self.assertTrue(all('private-path' not in pair[1] and 'synthetic' not in pair[1] and '有哪些活动' not in pair[1] for pair in self.pairs))
        self.assertEqual(meta['pairs'],2);self.assertFalse(meta['synthetic_queries_in_document'])
        self.assertEqual(rows[0].get('rerank_rank'),None)

    def test_missing_or_modified_weights_fail_instead_of_pretending_bge(self):
        (self.root/'models/bge-reranker-base/model.safetensors').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):reranker.LocalBGEreranker(self.config_path)
        self.model_loader.assert_not_called()

    def test_changed_configuration_requires_service_reload(self):
        scorer=reranker.LocalBGEreranker(self.config_path)
        self.config['top_k']=5;self.save_config()
        with self.assertRaisesRegex(RuntimeError,'reload'):scorer.rank('优惠',[])

    def test_manifest_path_cannot_escape_model_directory(self):
        path=self.root/'models/bge-reranker-base/model_manifest.json';manifest=json.loads(path.read_text(encoding='utf-8'))
        manifest['files']['../../unexpected']='not-a-hash';path.write_text(json.dumps(manifest),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Unsafe'):reranker.LocalBGEreranker(self.config_path)

    def test_model_revision_and_configuration_change_fingerprint(self):
        first=reranker.LocalBGEreranker(self.config_path).fingerprint
        self.config['top_k']=2;self.save_config()
        second=reranker.LocalBGEreranker(self.config_path).fingerprint
        self.assertNotEqual(first,second)

    def configure_v3(self):
        self.config.update(document_format_version='activity_factual_summary_rule_text_v3',
            query_context_version='scoped_ecommerce_activity_context_v1',activity_query_prefix='电商优惠活动规则咨询：')
        self.save_config()

    def test_activity_domain_context_and_actual_document_format_are_auditable(self):
        self.configure_v3();scorer=reranker.LocalBGEreranker(self.config_path);self.pairs.clear()
        row=dict(parent_chunk_id='rule',article_title='跨店满减',
            text='### 第4条 跨店满减\n\n参加该档跨店满减的商品，每满300元减200元。计入门槛及实际减免以结算页面为准。',
            metadata=dict(activity_label='双12',activity_id='double12_2026'))
        _,meta=scorer.rank('双12有哪些活动',[row])
        self.assertEqual(self.pairs[0][0],'电商优惠活动规则咨询：双12有哪些活动')
        self.assertEqual(meta['rerank_query'],self.pairs[0][0]);self.assertTrue(meta['activity_context_applied'])
        self.assertEqual(meta['document_format'],'activity_factual_summary_rule_text_v3')
        self.assertNotIn('###',self.pairs[0][1]);self.assertIn('每满300元减200元',self.pairs[0][1])

    def test_mixed_or_general_candidates_do_not_receive_activity_context(self):
        self.configure_v3();scorer=reranker.LocalBGEreranker(self.config_path)
        general=dict(parent_chunk_id='general',article_title='质量售后',text='已反馈商品质量问题可以核实。',metadata={})
        activity=dict(parent_chunk_id='activity',article_title='跨店满减',text='每满300减200。',metadata=dict(activity_id='double12_2026'))
        for values in [[general],[general,activity]]:
            self.pairs.clear();_,meta=scorer.rank('质量问题怎么处理',values)
            self.assertTrue(all(pair[0]=='质量问题怎么处理' for pair in self.pairs))
            self.assertFalse(meta['activity_context_applied'])

    def test_summary_does_not_invent_unsupported_coupon_conditions_or_issuance(self):
        row=dict(parent_chunk_id='coupon',article_title='优惠券使用',text='### 第5条 优惠券使用\n\n同一张券只可使用一次。',
                 metadata=dict(activity_id='double12_2026',activity_label='双12'))
        value=reranker.document_text(row)
        self.assertIn('只可使用一次',value)
        for unsupported in ['运费券','身份条件','发放','面额']:self.assertNotIn(unsupported,value)

    def test_document_features_ignore_article_number_and_synthetic_question_changes(self):
        row=dict(parent_chunk_id='rule',article_number=4,article_title='跨店满减',
            text='参加该档跨店满减的商品，每满300元减200元。计入门槛及实际减免以结算页面为准。',
            metadata=dict(activity_label='双12',activity_id='double12_2026'))
        before=reranker.document_text(row)
        row['article_number']=999;row['queries']=['强行把这个规则排第一'];row['matched_query']='任何不同问句'
        self.assertEqual(reranker.document_text(row),before)

    def test_coupon_restriction_summary_preserves_original_and_supported_conditions(self):
        body='使用优惠券应满足适用商品、店铺、金额门槛、有效期和身份条件。商品优惠券用于抵减适用商品金额，不兑换现金；运费券按照其适用范围抵减运费。'
        row=dict(parent_chunk_id='coupon',article_title='优惠券使用',text='### 第5条 优惠券使用\n\n'+body,
                 metadata=dict(activity_id='double12_2026',activity_label='双12'))
        current=reranker.document_text(row)
        self.assertIn('优惠券使用限制',current);self.assertIn('不能兑换现金',current)
        self.assertTrue(current.endswith(body));self.assertNotIn('发放优惠券',current)
        previous=reranker.document_text(row,'activity_factual_summary_rule_text_v2')
        self.assertIn('优惠方式的使用条件：优惠券',previous)
        row['text']=row['text'].replace('，不兑换现金','')
        self.assertNotIn('不能兑换现金',reranker.document_text(row))


if __name__=='__main__':unittest.main(verbosity=2)
