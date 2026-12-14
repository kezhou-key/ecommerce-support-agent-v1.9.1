"""Quality review API checks against a separate real BERT/Qdrant product instance."""
import json,os,unittest
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from pathlib import Path

BASE=os.environ.get('CS_AGENT_TEST_URL','http://127.0.0.1:8891')

def api(path,body=None,token=None,origin=None):
    headers={'Content-Type':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    if origin:headers['Origin']=origin
    req=Request(BASE+path,json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers=headers)
    try:
        with urlopen(req,timeout=30) as response:return response.status,json.load(response)
    except HTTPError as error:return error.code,json.load(error)

class QualityHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _,v=api('/api/login',{'user':'jack'});cls.token=v['token']
        _,v=api('/api/login',{'user':'tom'});cls.other=v['token']
        _,v=api('/api/orders',token=cls.token);cls.orders=v['orders'];cls.custom=next(o for o in cls.orders if o['custom_made'])
    def setUp(self):
        _,v=api('/api/sessions',{},self.token);self.sid=v['session']['id']
    def tearDown(self):api('/api/end',{'session_id':self.sid,'outcome':'closed'},self.token)
    def chat(self,text):
        code,value=api('/api/chat',{'session_id':self.sid,'text':text},self.token)
        self.assertEqual(code,200,value);return value
    def initial(self):return self.chat('我要退货'+self.custom['id'])
    def offer(self):
        self.initial();return self.chat('它的质量有问题')['message']['handoff_offer']
    def check_copy(self,message):
        self.assertIn('质量',message['content']);self.assertIn('人工',message['content']);self.assertIn('退款',message['content'])
        self.assertRegex(message['content'],r'审核.{0,14}通过|符合.{0,8}退款')
        self.assertNotIn('不能把无理由限制扩大为所有售后都不处理',message['content'])
        self.assertTrue(message['handoff_offer']['id'])
    def test_01_original_two_turn_record_replays_with_complete_guidance_and_offer(self):
        _,before=api('/api/orders/'+self.custom['id'],token=self.token)
        first=self.initial();self.check_copy(first['message'])
        self.assertFalse(first['message']['handoff_offer']['quality_reported']);self.assertEqual(first['session']['status'],'ongoing')
        second=self.chat('它的质量有问题');self.check_copy(second['message'])
        self.assertTrue(second['message']['handoff_offer']['quality_reported']);self.assertEqual(second['session']['state']['slots']['order_id'],self.custom['id'])
        self.assertEqual(second['session']['status'],'ongoing')
        _,after=api('/api/orders/'+self.custom['id'],token=self.token);self.assertEqual(before,after)
    def test_02_confirm_is_idempotent_and_never_refunds_order(self):
        offer=self.offer();_,before=api('/api/orders/'+self.custom['id'],token=self.token)
        body=dict(session_id=self.sid,offer_id=offer['id'],issue_description='它的质量有问题')
        code,value=api('/api/handoff',body,self.token);self.assertEqual(code,200,value)
        self.assertEqual(value['session']['status'],'transferred')
        ticket=value['message']['handoff'];self.assertEqual(ticket['kind'],'handoff');self.assertEqual(ticket['review_context']['review_status'],'待人工核实')
        code,replay=api('/api/handoff',body,self.token);self.assertEqual(code,200,replay)
        self.assertTrue(replay['replayed']);self.assertEqual(value['message']['id'],replay['message']['id'])
        _,after=api('/api/orders/'+self.custom['id'],token=self.token);self.assertEqual(before,after)
    def test_03_unreported_reason_required(self):
        offer=self.initial()['message']['handoff_offer']
        code,_=api('/api/handoff',dict(session_id=self.sid,offer_id=offer['id']),self.token);self.assertEqual(code,400)
        code,v=api('/api/handoff',dict(session_id=self.sid,offer_id=offer['id'],issue_description='尺寸与确认的定制要求不一致'),self.token)
        self.assertEqual(code,200,v);self.assertEqual(v['session']['status'],'transferred')
    def test_04_foreign_session_and_changed_order_rejected(self):
        offer=self.offer();body=dict(session_id=self.sid,offer_id=offer['id'],issue_description='质量有问题')
        code,_=api('/api/handoff',body,self.other);self.assertEqual(code,404)
        api('/api/bind-order',dict(session_id=self.sid,order_id=self.orders[0]['id']),self.token)
        code,_=api('/api/handoff',body,self.token);self.assertEqual(code,400)
    def test_05_invalid_offer_and_ended_session_rejected(self):
        offer=self.offer();body=dict(session_id=self.sid,offer_id='HOinvalid',issue_description='质量有问题')
        code,_=api('/api/handoff',body,self.token);self.assertEqual(code,400)
        api('/api/end',{'session_id':self.sid,'outcome':'closed'},self.token);body['offer_id']=offer['id']
        code,_=api('/api/handoff',body,self.token);self.assertEqual(code,400)
    def test_06_sensitive_description_auth_and_origin_guard(self):
        offer=self.offer();body=dict(session_id=self.sid,offer_id=offer['id'],issue_description='我的支付密码是123456')
        code,_=api('/api/handoff',body,self.token);self.assertEqual(code,400)
        _,v=api('/api/session?id='+self.sid,token=self.token);self.assertNotIn('123456',json.dumps(v))
        body['issue_description']='商品有质量问题'
        code,_=api('/api/handoff',body);self.assertEqual(code,401)
        code,_=api('/api/handoff',body,self.token,origin='https://untrusted.invalid');self.assertEqual(code,401)

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(QualityHTTPTests))
    path=Path(__file__).parent/'data'/'quality_http_test_result.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),success=result.wasSuccessful())),encoding='utf-8')
    raise SystemExit(0 if result.wasSuccessful() else 1)
