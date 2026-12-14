"""API acceptance checks with the actual BERT and Qdrant services."""
import json,time,unittest,os
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from pathlib import Path

BASE=os.environ.get('CS_AGENT_TEST_URL','http://127.0.0.1:8890')
RESULTS=[]
def request(path,body=None,token=None):
    headers={}
    if token:headers['Authorization']='Bearer '+token
    if body is not None:headers['Content-Type']='application/json'
    req=Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
    try:
        with urlopen(req,timeout=50) as response:return response.status,json.loads(response.read())
    except HTTPError as error:return error.code,json.loads(error.read())

class ProductTests(unittest.TestCase):
    def test_25_workbench_keys_save_without_returning_plaintext(self):
        keys={'fast':'mock-api-test-fast-only-local','answer':'mock-api-test-answer-only-local'}
        code,result=request('/api/settings',{'api_keys':keys},self.jack)
        self.assertEqual(code,200,result)
        for role in keys:
            self.assertTrue(result['llm'][role]['key_present'])
            self.assertEqual(result['llm'][role]['key_source'],'workbench')
        for path in ['/api/settings','/api/status','/api/bootstrap']:
            _,value=request(path,token=self.jack);encoded=json.dumps(value)
            for secret in keys.values():self.assertNotIn(secret,encoded)
        for path in ['/data/credentials/llm_keys.dpapi.json','/credentials/llm_keys.dpapi.json']:
            code,_=request(path,token=self.jack);self.assertEqual(code,404)

    def test_26_blank_keeps_keys_and_invalid_settings_are_atomic(self):
        code,result=request('/api/settings',{'api_keys':{'fast':'','answer':''}},self.jack)
        self.assertEqual(code,200,result)
        self.assertTrue(all(v['key_source']=='workbench' for v in result['llm'].values()))
        before=result['settings']['fast_llm_model']
        code,_=request('/api/settings',{'fast_llm_model':'should-not-save','api_keys':{'fast':'invalid key with spaces'}},self.jack)
        self.assertEqual(code,400)
        _,result=request('/api/settings',token=self.jack)
        self.assertEqual(result['settings']['fast_llm_model'],before)
        self.assertEqual(result['llm']['fast']['key_source'],'workbench')

    def test_27_keys_require_login_and_valid_origin(self):
        code,_=request('/api/settings',{'api_keys':{'fast':'mock-unauthenticated-test'}})
        self.assertEqual(code,401)
        req=Request(BASE+'/api/settings',data=json.dumps({'api_keys':{'fast':'mock-cross-origin-test'}}).encode(),
                    headers={'Content-Type':'application/json','Authorization':'Bearer '+self.jack,'Origin':'https://untrusted.invalid'})
        with self.assertRaises(HTTPError) as error:urlopen(req,timeout=5)
        self.assertEqual(error.exception.code,401)

    def test_23_three_customer_catalogs_are_distinct(self):
        catalogs=[]
        for name in ['jack','tom','mary']:
            _,login=request('/api/login',{'user':name})
            _,value=request('/api/orders',token=login['token'])
            self.assertEqual(len(value['orders']),24)
            self.assertTrue(all(o['user_name']==name for o in value['orders']))
            catalogs.append({o['product_name'] for o in value['orders']})
            self.assertGreaterEqual(len({o['quantity'] for o in value['orders']}),4)
        self.assertEqual(len(set.union(*catalogs)),72)

    def test_24_new_catalog_names_resolve_in_real_chat(self):
        for name,keyword,title in [('tom','洗衣液','家庭装低泡洗衣液'),('mary','化妆棉','天然纯棉化妆棉')]:
            _,login=request('/api/login',{'user':name});token=login['token']
            _,value=request('/api/sessions',{},token);sid=value['session']['id']
            code,value=request('/api/chat',{'session_id':sid,'text':f'帮我查一下{keyword}的快递到哪里了？'},token)
            self.assertEqual(code,200,value)
            self.assertEqual(value['message']['intent'],'logistics')
            self.assertEqual(value['session']['state']['slots']['product_name'],title)
            request('/api/end',{'session_id':sid,'outcome':'closed'},token)

    @classmethod
    def setUpClass(cls):
        for _ in range(30):
            status,health=request('/health')
            if health['status']=='ready':break
            if health['status']=='error':raise RuntimeError('Local models failed to load')
            time.sleep(1)
        else:raise RuntimeError('Local model warmup timeout')
        _,v=request('/api/login',{'user':'jack'});cls.jack=v['token']
        _,v=request('/api/login',{'user':'tom'});cls.tom=v['token']
        _,v=request('/api/bootstrap',token=cls.jack);cls.orders=v['orders']
    def setUp(self):
        code,v=request('/api/sessions',{},self.jack);self.assertEqual(code,200);self.sid=v['session']['id']
    def tearDown(self):request('/api/end',{'session_id':self.sid,'outcome':'closed'},self.jack)
    def chat(self,text,index=None):
        if index is not None:
            code,_=request('/api/bind-order',{'session_id':self.sid,'order_id':self.orders[index]['id']},self.jack);self.assertEqual(code,200)
        code,value=request('/api/chat',{'session_id':self.sid,'text':text},self.jack)
        self.assertEqual(code,200,value);return value
    def test_01_identity_isolation(self):
        code,_=request('/api/orders/'+self.orders[0]['id'],token=self.tom);self.assertEqual(code,404)
        code,_=request('/api/orders?user_id=u_jack',token=self.tom);self.assertEqual(code,401)
        code,_=request('/api/session?id='+self.sid,token=self.tom);self.assertEqual(code,404)
        _,v=request('/api/orders',token=self.tom);self.assertEqual(len(v['orders']),24);self.assertTrue(all(o['user_id']=='u_tom' for o in v['orders']))
    def test_02_sensitive_gate_precedes_models(self):
        _,before=request('/api/status',token=self.jack)
        value=self.chat('我的支付密码是123456，帮我处理。')
        self.assertTrue(value['message']['blocked']);self.assertEqual(value['message']['trace'][0]['node'],'N0')
        _,after=request('/api/status',token=self.jack);self.assertEqual(before['bert_calls'],after['bert_calls'])
        _,v=request('/api/session?id='+self.sid,token=self.jack)
        self.assertNotIn('123456',json.dumps(v,ensure_ascii=False))
    def test_03_actual_logistics(self):
        v=self.chat('帮我查一下这个订单的快递到哪里了？',0)
        self.assertEqual(v['message']['intent'],'logistics');self.assertIn(self.orders[0]['parcels'][0]['tracking_number'],v['message']['content'])
        self.assertTrue(v['message']['prediction']['probabilities'])
    def test_04_refund_is_not_fabricated_arrival(self):
        v=self.chat('这笔退款审核通过了，为什么钱还没到账？',2)
        self.assertEqual(v['message']['intent'],'refund_progress');self.assertIn('退款处理中',v['message']['content']);self.assertNotIn('已到账',v['message']['content'])
    def test_05_custom_return_policy(self):
        v=self.chat('这是按我尺寸做的窗帘，我现在不想要了，能无理由退吗？',4)
        self.assertEqual(v['message']['intent'],'return_consult');self.assertTrue(v['message']['rag']['passed'])
        self.assertIn('不适用',v['message']['content']);self.assertIn('质量',v['message']['content']);self.assertIsNone(v['message']['proposal'])
    def test_06_complaint_interrupts(self):
        v=self.chat('你们这质量就这样？东西这么差还推卸责任！',0)
        self.assertEqual(v['session']['status'],'transferred');self.assertEqual(v['message']['intent'],'transfer_human');self.assertTrue(v['message']['handoff']['id'])
    def test_07_pending_multi_intents(self):
        v=self.chat('我想退这双运动鞋，顺便查一下耳机的快递。',5)
        self.assertEqual(len(v['session']['state']['pending_intents']),1)
        action=v['message']['proposal']['id']
        waiting=self.chat('继续')
        self.assertEqual(waiting['session']['state']['current_intent'],'return_consult')
        self.assertEqual(len(waiting['session']['state']['pending_intents']),1)
        code,confirmed=request('/api/actions',{'session_id':self.sid,'action_id':action,'confirmed':True},self.jack)
        self.assertEqual(code,200,confirmed)
        v=self.chat('继续');self.assertEqual(v['session']['state']['current_intent'],'logistics');self.assertTrue(v['session']['state']['awaiting_order'])
    def test_08_followup_order_lock(self):
        v=self.chat('帮我查一下耳机的快递。');self.assertTrue(v['session']['state']['awaiting_order']);self.assertGreater(len(v['message']['candidates']),1)
        v=self.chat(self.orders[0]['id']);self.assertEqual(v['session']['state']['slots']['order_id'],self.orders[0]['id'])
        self.assertTrue(any(n.get('bert_skipped') for n in v['message']['trace']))
    def test_09_address_confirm_and_recheck(self):
        oid=self.orders[1]['id'];_,before=request('/api/orders/'+oid,token=self.jack)
        code,v=request('/api/prepare-action',{'session_id':self.sid,'order_id':oid,'kind':'address'},self.jack);self.assertEqual(code,200)
        _,unchanged=request('/api/orders/'+oid,token=self.jack);self.assertEqual(before,unchanged)
        address='上海市 浦东新区 模拟测试路 120号 二楼'
        code,v=request('/api/actions',{'session_id':self.sid,'action_id':v['proposal']['id'],'confirmed':True,'address':address},self.jack);self.assertEqual(code,200);self.assertEqual(v['order']['address'],address)
        code,_=request('/api/prepare-action',{'session_id':self.sid,'order_id':self.orders[0]['id'],'kind':'address'},self.jack);self.assertEqual(code,400)
    def test_10_return_ticket_not_refund(self):
        oid=self.orders[9]['id'];code,v=request('/api/prepare-action',{'session_id':self.sid,'order_id':oid,'kind':'return'},self.jack);self.assertEqual(code,200)
        action=v['proposal']['id'];code,v=request('/api/actions',{'session_id':self.sid,'action_id':action,'confirmed':True},self.jack)
        self.assertEqual(code,200);self.assertEqual(v['order']['after_sale']['status'],'退货申请待审核');self.assertIsNone(v['order']['refund'])
        code,_=request('/api/actions',{'session_id':self.sid,'action_id':action,'confirmed':True},self.jack);self.assertEqual(code,400)
    def test_11_timeout_and_memory(self):
        self.chat('帮我查一下这个订单的物流。',0)
        code,v=request('/api/tick',{'session_id':self.sid,'advance':120},self.jack);self.assertEqual(code,200);self.assertEqual(v['session']['status'],'ongoing')
        self.assertEqual(v['events'],[dict(content='您还在吗？',stage=120)])
        _,v=request('/api/tick?id='+self.sid,token=self.jack);self.assertEqual(v['events'],[])
        code,v=request('/api/tick',{'session_id':self.sid,'advance':240},self.jack);self.assertEqual(code,200);self.assertEqual(v['session']['status'],'ongoing')
        self.assertEqual(v['events'],[dict(content='会话将在5分钟后关闭',stage=360)])
        code,v=request('/api/tick',{'session_id':self.sid,'advance':240},self.jack);self.assertEqual(code,200);self.assertEqual(v['session']['status'],'timed_out')
        self.assertEqual(v['events'],[dict(content='会话因600秒无输入已结束，摘要已保存。',stage=600)])
        _,v=request('/api/bootstrap',token=self.jack);self.assertIn(self.orders[0]['id'],v['memory']['key_orders'])
        _,v=request('/api/sessions',{},self.jack);self.assertTrue(v['session']['state']['memory'])
    def test_12_settings_default_and_llm_truth(self):
        _,v=request('/api/settings',token=self.jack);self.assertEqual(v['settings']['intent_threshold'],.95);self.assertFalse(v['llm']['fast']['configured']);self.assertFalse(v['llm']['answer']['configured']);self.assertNotIn('llm_model',v['settings']);self.assertNotEqual(v['settings']['fast_llm_key_env'],v['settings']['answer_llm_key_env'])
    def test_13_rag_cache_version_and_reuse(self):
        v=self.chat('这是按我尺寸做的窗帘，我现在不想要了，能无理由退吗？',4);self.assertTrue(v['message']['rag']['passed'])
        v=self.chat('这是按我尺寸做的窗帘，我现在不想要了，能无理由退吗？');self.assertEqual(v['message']['cache_mode'],'direct')
    def test_14_explicit_handoff_interrupts_queued_requests(self):
        v=self.chat('帮我查一下物流，顺便帮我转人工。',0)
        self.assertEqual(v['session']['status'],'transferred');self.assertEqual(v['message']['intent'],'transfer_human')
    def test_15_order_correction_overwrites_slot(self):
        self.chat('帮我查一下这个订单的物流。',0)
        v=self.chat('不是刚才那笔，是订单'+self.orders[3]['id'])
        self.assertEqual(v['session']['state']['slots']['order_id'],self.orders[3]['id']);self.assertEqual(v['message']['intent'],'logistics')
    def test_16_cancel_is_confirmed_and_not_posted_refund(self):
        oid=self.orders[14]['id'];code,v=request('/api/prepare-action',{'session_id':self.sid,'order_id':oid,'kind':'cancel'},self.jack);self.assertEqual(code,200)
        code,v=request('/api/actions',{'session_id':self.sid,'action_id':v['proposal']['id'],'confirmed':True},self.jack);self.assertEqual(code,200)
        self.assertEqual(v['order']['status'],'cancelled');self.assertEqual(v['order']['refund']['status'],'取消退款待审核');self.assertIsNone(v['order']['refund']['posted_at'])
    def test_17_shipping_fee_policy_uses_real_order_entitlement(self):
        v=self.chat('申请退货的运费由谁承担？',5)
        self.assertEqual(v['message']['intent'],'return_consult');self.assertIn('必要运输费用',v['message']['content'])
    def test_18_promotion_has_expired_in_simulation_clock(self):
        v=self.chat('双十一每满300减50，优惠券能叠加使用吗？')
        self.assertEqual(v['message']['intent'],'promo_1111');self.assertIn('双11',v['message']['content'])
        self.assertRegex(v['message']['content'],r'已(?:经|于[^。\n]{0,40})?结束')
        self.assertRegex(v['message']['content'][:160],r'不一定|互斥|使用条件')
    def test_19_feedback_does_not_allow_another_users_message(self):
        v=self.chat('你好');mid=v['message']['id']
        code,_=request('/api/feedback',{'message_id':mid,'rating':'up'},self.tom);self.assertEqual(code,401)
        code,_=request('/api/feedback',{'message_id':mid,'rating':'up'},self.jack);self.assertEqual(code,200)
    def test_20_two_followups_then_handoff(self):
        v=self.chat('帮我查一下快递到哪了？');self.assertTrue(v['session']['state']['awaiting_order'])
        v=self.chat('我记不清是哪笔了');self.assertEqual(v['session']['state']['followup_rounds'],2)
        v=self.chat('还是找不到');self.assertEqual(v['session']['status'],'transferred')
    def test_21_role_settings_are_independent_over_http(self):
        _,original=request('/api/settings',token=self.jack)
        try:
            code,v=request('/api/settings',dict(fast_llm_provider='测试快速供应商',fast_llm_model='router-placeholder'),self.jack)
            self.assertEqual(code,200);self.assertEqual(v['llm']['fast']['model'],'router-placeholder')
            self.assertEqual(v['settings']['answer_llm_model'],original['settings']['answer_llm_model'])
            code,v=request('/api/settings',dict(answer_llm_provider='测试回答供应商',answer_llm_model='answer-placeholder'),self.jack)
            self.assertEqual(code,200);self.assertEqual(v['llm']['answer']['model'],'answer-placeholder')
            self.assertEqual(v['settings']['fast_llm_model'],'router-placeholder')
            self.assertFalse(v['llm']['fast']['configured']);self.assertFalse(v['llm']['answer']['configured'])
        finally:
            keys=['fast_llm_provider','fast_llm_model','answer_llm_provider','answer_llm_model']
            request('/api/settings',{k:original['settings'][k] for k in keys},self.jack)
    def test_22_shared_settings_field_cannot_route_both_roles(self):
        code,v=request('/api/settings',dict(llm_model='deprecated-shared-model'),self.jack)
        self.assertEqual(code,400)

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(ProductTests);result=unittest.TextTestRunner(verbosity=2).run(suite)
    target=Path(__file__).resolve().parent/'data'/'api_test_result.json'
    target.write_text(json.dumps(dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),success=result.wasSuccessful()),indent=2),encoding='utf-8')
    raise SystemExit(0 if result.wasSuccessful() else 1)
