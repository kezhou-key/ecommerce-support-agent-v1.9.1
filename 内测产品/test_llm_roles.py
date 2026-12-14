"""Real HTTP protocol checks against two separate local test endpoints."""
import copy,json,os,sqlite3,tempfile,threading,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from store import Store
from llm_clients import LLM,general_policy_obligations,general_policy_issues
from engine import Engine

class Provider(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.received.append(dict(path=self.path,body=payload,authorization=self.headers.get('Authorization')))
        if self.server.fail:
            self.send_response(503);self.end_headers();return
        content=self.server.content
        response=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(content,ensure_ascii=False)))],
            model=payload['model'],usage=dict(total_tokens=12))).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(response)));self.end_headers();self.wfile.write(response)

class RoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fast_server=ThreadingHTTPServer(('127.0.0.1',0),Provider)
        cls.answer_server=ThreadingHTTPServer(('127.0.0.1',0),Provider)
        for server in [cls.fast_server,cls.answer_server]:threading.Thread(target=server.serve_forever,daemon=True).start()
    @classmethod
    def tearDownClass(cls):
        for server in [cls.fast_server,cls.answer_server]:server.shutdown();server.server_close()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'roles.sqlite';self.store=Store(self.path)
        self.env=patch.dict(os.environ,{'FAST_TEST_API_KEY':'test-only-fast-credential','ANSWER_TEST_API_KEY':'test-only-answer-credential'})
        self.env.start()
        for server in [self.fast_server,self.answer_server]:server.received=[];server.fail=False
        self.fast_server.content=dict(intent='logistics',rewritten_query='查询当前订单物流',emotion='中性',slots={})
        self.answer_server.content=dict(sentences=[dict(text='订单运输中。',evidence_ids=['order'])])
        self.fast=LLM(self.store,'fast');self.answer=LLM(self.store,'answer')
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def configure(self,role):
        server=self.fast_server if role=='fast' else self.answer_server
        self.store.settings({role+'_llm_provider':'router-vendor' if role=='fast' else 'answer-vendor',
            role+'_llm_base_url':f'http://127.0.0.1:{server.server_port}/v1',role+'_llm_model':'tiny-router' if role=='fast' else 'reply-pro',
            role+'_llm_key_env':'FAST_TEST_API_KEY' if role=='fast' else 'ANSWER_TEST_API_KEY',
            role+'_llm_timeout':2 if role=='fast' else 7,role+'_llm_max_tokens':128 if role=='fast' else 1024,
            role+'_llm_temperature':0 if role=='fast' else .4})
    def answer_request(self):return self.answer.answer('订单到哪了','logistics',[dict(id='order',text='订单运输中。')],[],'规则兜底')
    def test_01_distinct_endpoints_models_credentials_and_parameters(self):
        self.configure('fast');self.configure('answer')
        fast,error=self.fast.contextual_intent('我的那件呢',[]);reply,meta=self.answer_request()
        self.assertIsNone(error);self.assertEqual(fast['_llm']['role'],'fast');self.assertEqual(meta['llm_role'],'answer')
        self.assertEqual(meta['source'],'llm');self.assertEqual(reply,'订单运输中。')
        for server,model,key,tokens,temp in [(self.fast_server,'tiny-router','test-only-fast-credential',128,0),
            (self.answer_server,'reply-pro','test-only-answer-credential',1024,.4)]:
            self.assertEqual(len(server.received),1);got=server.received[0]
            self.assertEqual(got['path'],'/v1/chat/completions');self.assertEqual(got['body']['model'],model)
            self.assertEqual(got['authorization'],'Bearer '+key);self.assertEqual(got['body']['max_tokens'],tokens);self.assertEqual(got['body']['temperature'],temp)
        self.assertEqual(self.fast.last_call['timeout_seconds'],2);self.assertEqual(self.answer.last_call['timeout_seconds'],7)
    def test_02_fast_only_does_not_fill_answer_configuration(self):
        self.configure('fast');value,error=self.fast.contextual_intent('快递呢',[]);reply,meta=self.answer_request()
        self.assertIsNone(error);self.assertEqual(reply,'规则兜底');self.assertEqual(meta['source'],'evidence_template')
        self.assertFalse(meta['llm_call']['actual_called']);self.assertEqual(len(self.answer_server.received),0)
    def test_03_answer_only_is_not_used_as_router(self):
        self.configure('answer');value,error=self.fast.contextual_intent('快递呢',[]);reply,meta=self.answer_request()
        self.assertIsNone(value);self.assertIn('快速LLM',error);self.assertEqual(meta['source'],'llm');self.assertEqual(self.fast_server.received,[])
    def test_04_fast_failure_does_not_redirect_to_answer(self):
        self.configure('fast');self.configure('answer');self.fast_server.fail=True
        value,error=self.fast.contextual_intent('快递呢',[])
        self.assertIsNone(value);self.assertEqual(len(self.fast_server.received),2);self.assertEqual(self.answer_server.received,[])
        self.assertEqual(self.answer_request()[1]['source'],'llm')
    def test_05_answer_failure_does_not_redirect_to_fast(self):
        self.configure('fast');self.configure('answer');self.answer_server.fail=True
        self.assertEqual(self.answer_request()[1]['source'],'evidence_template');self.assertEqual(len(self.answer_server.received),2)
        self.assertEqual(self.fast_server.received,[]);self.assertIsNone(self.fast.contextual_intent('快递呢',[])[1])
    def test_06_roles_can_be_disabled_independently(self):
        self.configure('fast');self.configure('answer');self.store.settings(dict(fast_llm_enabled=False))
        self.assertIsNone(self.fast.contextual_intent('快递呢',[])[0]);self.assertEqual(self.fast_server.received,[])
        self.assertTrue(self.answer.status()['operational']);self.assertEqual(self.answer_request()[1]['source'],'llm')
    def test_07_wrong_role_method_is_rejected(self):
        with self.assertRaises(ValueError):self.answer.contextual_intent('快递呢',[])
        with self.assertRaises(ValueError):self.fast.answer('问题','logistics',[],[],'兜底')
    def test_08_unsupported_amount_falls_back(self):
        self.configure('answer');self.answer_server.content=dict(sentences=[dict(text='将赔付999元。',evidence_ids=['order'])])
        self.assertEqual(self.answer_request()[0],'规则兜底')
    def test_09_unexecuted_action_falls_back(self):
        self.configure('answer');self.answer_server.content=dict(sentences=[dict(text='退款已到账。',evidence_ids=['order'])])
        self.assertEqual(self.answer_request()[0],'规则兜底')
    def test_10_router_output_is_schema_checked(self):
        self.configure('fast');self.fast_server.content=dict(intent='invented_intent',rewritten_query='查询',slots={})
        self.assertIsNone(self.fast.contextual_intent('快递呢',[])[0])
    def test_11_new_defaults_have_two_independent_namespaces(self):
        cfg=self.store.get_settings();self.assertNotIn('llm_model',cfg)
        self.assertEqual(cfg['fast_llm_key_env'],'CS_AGENT_FAST_API_KEY');self.assertEqual(cfg['answer_llm_key_env'],'CS_AGENT_ANSWER_API_KEY')
        self.assertFalse(self.fast.status()['configured']);self.assertFalse(self.answer.status()['configured'])
    def test_12_legacy_config_migrates_only_to_answer_without_losing_orders(self):
        with self.store.connect() as db:
            db.execute("DELETE FROM settings WHERE key='llm_config_schema_version'")
            for key,value in dict(llm_base_url='http://127.0.0.1:1/v1',llm_model='legacy-shared',llm_key_env='LEGACY_API_KEY',llm_enabled=True).items():
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value)))
        reopened=Store(self.path);cfg=reopened.get_settings()
        self.assertEqual(cfg['answer_llm_model'],'legacy-shared');self.assertEqual(cfg['answer_llm_key_env'],'LEGACY_API_KEY')
        self.assertEqual(cfg['fast_llm_model'],'');self.assertEqual(cfg['fast_llm_base_url'],'');self.assertEqual(len(reopened.orders('u_jack')),24)
        reopened.settings(dict(answer_llm_model='new-answer'))
        self.assertEqual(Store(self.path).get_settings()['answer_llm_model'],'new-answer')
    def test_13_partial_role_save_and_invalid_settings_are_atomic(self):
        self.configure('answer');before=copy.deepcopy(self.store.get_settings());self.configure('fast');after=self.store.get_settings()
        self.assertEqual({k:v for k,v in after.items() if k.startswith('answer_')},{k:v for k,v in before.items() if k.startswith('answer_')})
        with self.assertRaises(ValueError):self.store.settings(dict(fast_llm_model='not-saved',answer_llm_timeout=0))
        self.assertEqual(self.store.get_settings()['fast_llm_model'],'tiny-router')
        with self.assertRaises(ValueError):self.store.settings(dict(llm_model='deprecated'))
    def test_14_metadata_does_not_expose_credentials(self):
        self.configure('fast');self.fast.contextual_intent('物流呢',[])
        public=json.dumps(dict(status=self.fast.status(),call=self.fast.last_call))
        self.assertNotIn('test-only-fast-credential',public)
    def test_23_query_scope_is_validated_and_missing_legacy_field_is_unspecified(self):
        self.configure('fast');self.fast_server.content.update(intent='return_consult',query_scope='general_policy')
        value,error=self.fast.contextual_intent('退货需要什么条件',[])
        self.assertIsNone(error);self.assertEqual(value['query_scope'],'general_policy')
        self.assertIn('不需要关联订单',self.fast_server.received[-1]['body']['messages'][0]['content'].replace('无需关联订单','不需要关联订单'))
        self.fast_server.content.pop('query_scope');self.assertEqual(self.fast.contextual_intent('退货条件',[])[0]['query_scope'],'unspecified')
        self.fast_server.content['query_scope']='invented_scope';self.assertIsNone(self.fast.contextual_intent('退货条件',[])[0])
    def test_24_answer_prompt_omits_rag_provenance_and_keeps_business_facts(self):
        self.configure('answer')
        evidence=[dict(id='order',text='订单运输中。',data=dict(id='DD202600001',product_name='测试商品',paid_cents=12345,
            refund=dict(status='待处理',amount_cents=12345),fixture_version=2,user_id='not-needed-user-id')),
            dict(id='rule',text='优惠按互斥条件核对。',metadata=dict(article_number=35,activity_id='double11_2026',
                source_path='C:/private/never-send.md',source_sha256='not-needed-sha',generation=dict(queries=['private-generated-query'])))]
        reply,meta=self.answer.answer('可以叠加吗','promo_1111',evidence,[],'兜底')
        self.assertEqual(meta['source'],'llm')
        prompt=self.answer_server.received[-1]['body']['messages'][0]['content']
        for forbidden in ['C:/private/never-send.md','not-needed-sha','private-generated-query','not-needed-user-id','fixture_version']:
            self.assertNotIn(forbidden,prompt)
        for required in ['DD202600001','12345','待处理','double11_2026','互斥条件']:
            self.assertIn(required,prompt)
        self.assertLess(meta['llm_call']['evidence_characters_sent'],meta['llm_call']['evidence_characters_before'])
    def test_25_gate_uses_only_sent_business_evidence_not_diagnostic_numbers(self):
        self.configure('answer');self.answer_server.content=dict(sentences=[dict(text='可以优惠999元。',evidence_ids=['rule'])])
        reply,meta=self.answer.answer('能优惠多少','promo_1111',[dict(id='rule',text='具体优惠以结算结果为准。',
            metadata=dict(source_sha256='999',generation=dict(number=999)))],[],'核对结算条件后确认。')
        self.assertEqual(reply,'核对结算条件后确认。');self.assertEqual(meta['source'],'evidence_template')
        self.assertEqual(len(self.answer_server.received),1)
    def test_26_general_return_omitted_conditions_falls_back_and_keeps_api_usage(self):
        self.configure('answer');self.answer_server.content=dict(sentences=[dict(
            text='您收到商品后，从签收次日起算，70个自然日内都可以向商家提出无理由退货申请。',evidence_ids=['rule12'])])
        evidence=[dict(id='rule12',text='符合适用条件的商品，可自签收次日起70个自然日内提出无理由退货申请。'),
            dict(id='rule13',text='无理由退货商品应保持完好。'),dict(id='rule14',text='定制商品不适用无理由退货。')]
        fallback='符合适用条件、商品完好的商品可在70个自然日内申请；定制等例外商品不适用。'
        reply,meta=self.answer.answer('商品收到货几天内可以无条件退款','return_consult',evidence,[],fallback,
            requirements=dict(general_policy=True,policy_topic='return_eligibility'))
        self.assertEqual(reply,fallback);self.assertEqual(meta['source'],'evidence_template')
        call=meta['llm_call'];self.assertEqual(call['status'],'success');self.assertEqual(call['token_usage']['total_tokens'],12)
        self.assertEqual(call['validation_details']['answer']['error_type'],'GeneralPolicyCompletenessError')
        self.assertEqual(set(call['general_policy_validation']['issues']),{'missing_applicability_conditions','missing_goods_intact_condition','missing_return_exceptions'})
        self.assertEqual(len(self.answer_server.received),1)
    def test_27_general_return_preserves_required_conditions_and_exception(self):
        self.configure('answer');self.answer_server.content=dict(sentences=[
            dict(text='符合平台适用条件的商品，可自签收次日起70个自然日内申请无理由退货。',evidence_ids=['rule12']),
            dict(text='商品应保持完好，定制商品等例外不适用。',evidence_ids=['rule13','rule14'])])
        evidence=[dict(id='rule12',text='符合适用条件的商品，可自签收次日起70个自然日内提出无理由退货申请。'),
            dict(id='rule13',text='无理由退货商品应保持完好。'),dict(id='rule14',text='定制商品不适用无理由退货。')]
        reply,meta=self.answer.answer('退货期限和条件是什么','return_consult',evidence,[],'兜底',
            requirements=dict(general_policy=True,policy_topic='return_eligibility'))
        self.assertEqual(meta['source'],'llm');self.assertEqual(meta['llm_call']['general_policy_validation']['status'],'passed')
    def test_28_general_policy_guard_uses_sent_rule_conditions_and_current_topic(self):
        evidence=[dict(id='rule12',text='符合适用条件的商品，可在70个自然日内申请无理由退货。')]
        obligations=general_policy_obligations(evidence,dict(general_policy=True,policy_topic='return_eligibility'))
        self.assertFalse(obligations['intact']);self.assertFalse(obligations['exceptions'])
        self.assertEqual(general_policy_issues('符合适用条件的商品，可在70日内申请无理由退货。',obligations),[])
        self.assertIn('unconditional_refund_promise',general_policy_issues('符合条件就能无条件退款。',obligations))
        timing=general_policy_obligations(evidence,dict(general_policy=True,policy_topic='refund_timing'))
        self.assertEqual(general_policy_issues('银行卡入账需核对支付渠道处理时间。',timing),[])

class FakeServices:
    state='ready'
    def __init__(self,confidence,intent='logistics'):
        self.confidence=confidence;self.intent=intent
        self.assets=SimpleNamespace(chunks={'r46':dict(text='客服应如实说明服务身份和可提供的帮助。',metadata=dict(article_number=46))})
    def complaint_match(self,text):return None
    def predict(self,text):return dict(intent=self.intent,confidence=self.confidence,top3=[dict(intent=self.intent,score=self.confidence)],
        probabilities={self.intent:self.confidence},routing={'intent':self.intent})

class NodeRoutingTests(RoleTests):
    # Inherit fixtures/helpers, not the base test methods a second time.
    def test_15_low_confidence_uses_fast_then_answer_and_preserves_literal_order(self):
        self.configure('fast');self.configure('answer');orders=self.store.orders('u_jack');first,other=orders[0],orders[3]
        self.fast_server.content=dict(intent='logistics',rewritten_query='查订单'+other['id'],emotion='中性',slots=dict(order_id=other['id']))
        self.answer_server.content=dict(sentences=[dict(text='订单运输中。',evidence_ids=['order_'+first['id']])])
        engine=Engine(self.store,FakeServices(.4));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'查一下订单'+first['id'])
        self.assertEqual(result['message']['order']['id'],first['id']);self.assertEqual(result['message']['prediction']['confidence'],.4)
        self.assertEqual(len(self.fast_server.received),1);self.assertEqual(len(self.answer_server.received),1)
        roles=[t.get('llm_call',{}).get('role') for t in result['message']['trace'] if t.get('llm_call',{}).get('actual_called')]
        self.assertEqual(roles,['fast','answer'])
    def test_16_missing_slots_use_fast_but_do_not_invent_a_lock(self):
        self.configure('fast');self.configure('answer');self.fast_server.content=dict(intent='logistics',rewritten_query='查询耳机',emotion='中性',slots=dict(product_name='耳机'))
        engine=Engine(self.store,FakeServices(.99));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'降噪那件现在在哪儿？')
        self.assertEqual(len(self.fast_server.received),1);self.assertEqual(self.answer_server.received,[])
        self.assertEqual(len(result['message']['candidates']),2);self.assertNotIn('order_id',result['session']['state']['slots'])
        self.assertTrue(any(t['node']=='N2-LLM' for t in result['message']['trace']))
    def test_17_model_suggested_foreign_order_is_rejected(self):
        self.configure('fast');foreign=self.store.orders('u_tom')[0]
        self.fast_server.content=dict(intent='logistics',rewritten_query='查询订单',emotion='中性',slots=dict(order_id=foreign['id']))
        engine=Engine(self.store,FakeServices(.99));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'那件现在到哪里了？')
        self.assertEqual(result['message']['candidates'],[]);self.assertNotIn('order_id',result['session']['state']['slots'])
    def test_18_unavailable_fast_does_not_borrow_answer_for_clarification(self):
        self.configure('answer');engine=Engine(self.store,FakeServices(.4));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'那个问题呢？')
        self.assertTrue(result['message']['needs_clarification']);self.assertEqual(self.answer_server.received,[])
    def test_19_high_confidence_and_known_order_skip_fast(self):
        self.configure('fast');self.configure('answer');order=self.store.orders('u_jack')[0]
        self.answer_server.content=dict(sentences=[dict(text='订单运输中。',evidence_ids=['order_'+order['id']])])
        engine=Engine(self.store,FakeServices(.99));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'查订单'+order['id'])
        self.assertEqual(self.fast_server.received,[]);self.assertEqual(len(self.answer_server.received),1)
        self.assertEqual(result['message']['response_source'],'llm')
    def test_20_context_dependent_chitchat_still_goes_to_fast(self):
        self.configure('fast');self.configure('answer');self.fast_server.content=dict(intent='transfer_human',rewritten_query='当前客户对服务不满需要人工',emotion='愤怒',slots={})
        engine=Engine(self.store,FakeServices(.99,'chitchat'));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'我笑了')
        self.assertEqual(result['message']['intent'],'transfer_human');self.assertEqual(len(self.fast_server.received),1);self.assertEqual(self.answer_server.received,[])
    def test_21_plain_greeting_keeps_low_information_shortcut(self):
        self.configure('fast');self.configure('answer');engine=Engine(self.store,FakeServices(.99,'chitchat'));session=self.store.new_session('u_jack')
        engine.chat({'id':'u_jack','name':'jack'},session['id'],'你好')
        self.assertEqual(self.fast_server.received,[]);self.assertEqual(self.answer_server.received,[])
    def test_22_nontrivial_chitchat_can_use_answer_after_fast(self):
        self.configure('fast');self.configure('answer');self.fast_server.content=dict(intent='chitchat',rewritten_query='询问客服服务身份',emotion='中性',slots={})
        self.answer_server.content=dict(sentences=[dict(text='我可以说明客服身份与服务范围。',evidence_ids=['rule_46'])])
        engine=Engine(self.store,FakeServices(.99,'chitchat'));session=self.store.new_session('u_jack')
        result=engine.chat({'id':'u_jack','name':'jack'},session['id'],'你能说明自己的服务范围吗？')
        self.assertEqual(result['message']['response_source'],'llm');self.assertEqual(len(self.fast_server.received),1);self.assertEqual(len(self.answer_server.received),1)

# Remove inherited tests from the node fixture class: each scenario is run once.
for name in list(RoleTests.__dict__):
    if name.startswith('test_'):setattr(NodeRoutingTests,name,None)

if __name__=='__main__':unittest.main(verbosity=2)
