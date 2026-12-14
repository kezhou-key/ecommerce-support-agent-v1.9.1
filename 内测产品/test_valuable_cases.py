"""Valuable-case persistence tests use temporary databases and directories only."""
import copy,hashlib,json,tempfile,threading,unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from store import Store
from valuable_cases import save_valuable_case,safe_question_name,utf16_length,render_session_markdown
from server import Handler

MOMENT=datetime(2026,11,19,1,2,tzinfo=timezone.utc)

class ValuableCaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.store=Store(self.root/'business.sqlite');self.user=dict(id='u_mary',name='mary')
        self.directory=self.root/'价值用例';self.index=self.root/'archive.sqlite';self.sid=self.store.new_session('u_mary')['id']
    def tearDown(self):self.temp.cleanup()
    def pair(self,question='双十二有哪些活动？',answer='符合条件的参与商品按活动规则享受优惠。',sid=None,user=None):
        uid=(user or self.user)['id'];sid=sid or self.sid
        self.store.message(uid,sid,'user',question)
        return self.store.message(uid,sid,'assistant',answer,trace=[dict(node='N4',llm_call=dict(role='answer',usage=dict(prompt_tokens=120,completion_tokens=30,total_tokens=150)))],
            generation=dict(source='llm',token_usage_summary=dict(total_tokens=150)),order=dict(id='fixture-order',quantity=2))
    def save(self,sid=None,user=None,now=None):
        return save_valuable_case(self.store,user or self.user,sid or self.sid,self.directory,self.index,now or (lambda:MOMENT))
    def test_name_uses_shanghai_save_minute_and_first_persisted_question(self):
        self.pair('第一问：双十二有哪些活动？');self.pair('最后一问：满减怎么用？')
        result=self.save();self.assertTrue(result['filename'].startswith('202611190902第一问：双十二有哪些活动？'))
        self.assertNotIn('最后一问',result['filename']);self.assertTrue(result['filename'].endswith('.md'))
        self.assertEqual(result['message_count'],4)
    def test_complete_turns_trace_usage_and_order_snapshot_are_saved(self):
        assistant=self.pair();self.pair('这次满减规则是什么','参与条件以规则和结算明细为准。')
        for turn in range(3,9):self.pair(f'完整流程第{turn}问',f'完整流程第{turn}答')
        result=self.save();text=Path(result['path']).read_text(encoding='utf-8')
        self.assertEqual(text.count('## 客户'),8);self.assertEqual(text.count('## 客服'),8)
        self.assertIn('完整流程第8问',text);self.assertIn('完整流程第8答',text)
        self.assertIn(assistant['id'],text);self.assertIn('prompt_tokens',text);self.assertIn('token_usage_summary',text)
        self.assertIn('fixture-order',text);self.assertIn('quantity',text)
    def test_repeated_save_is_idempotent_and_new_turns_update_same_case(self):
        self.pair();first=self.save();target=Path(first['path']);before=target.stat().st_mtime_ns
        again=self.save(now=lambda:datetime(2026,11,20,tzinfo=timezone.utc))
        self.assertTrue(again['replayed']);self.assertFalse(again['updated']);self.assertEqual(again['path'],first['path']);self.assertEqual(target.stat().st_mtime_ns,before)
        self.pair('后续新增问题','后续新增答复')
        updated=self.save(now=lambda:datetime(2026,11,20,tzinfo=timezone.utc))
        self.assertTrue(updated['updated']);self.assertFalse(updated['replayed']);self.assertEqual(updated['path'],first['path'])
        self.assertIn('后续新增答复',target.read_text(encoding='utf-8'));self.assertEqual(len(list(self.directory.glob('*.md'))),1)
    def test_same_minute_same_question_other_sessions_never_overwrite(self):
        self.pair();one=self.save();sid2=self.store.new_session('u_mary')['id'];self.pair(sid=sid2)
        two=self.save(sid=sid2);self.assertNotEqual(one['filename'],two['filename'])
        self.assertIn(self.sid,Path(one['path']).read_text(encoding='utf-8'));self.assertIn(sid2,Path(two['path']).read_text(encoding='utf-8'))
        self.assertEqual(len(list(self.directory.glob('*.md'))),2)
    def test_foreign_existing_file_is_preserved(self):
        self.pair('同一个问题');self.directory.mkdir();existing=self.directory/'202611190902同一个问题.md';existing.write_text('existing file',encoding='utf-8')
        result=self.save();self.assertNotEqual(Path(result['path']),existing);self.assertEqual(existing.read_text(encoding='utf-8'),'existing file')
    def test_windows_filename_characters_and_long_unicode_are_safe_without_losing_body(self):
        question='../../C:\\敏感<>:"|?*\n\x00'+'原始问题😀'*200
        self.pair(question);result=self.save();filename=result['filename']
        self.assertFalse(any(c in filename for c in '<>:"/\\|?*\n\x00'));self.assertLessEqual(utf16_length(result['path']),240)
        self.assertTrue(Path(result['path']).resolve().is_relative_to(self.directory.resolve()))
        self.assertIn(question,Path(result['path']).read_text(encoding='utf-8'))
        self.assertTrue(safe_question_name('CON',30).startswith('_'))
    def test_empty_or_incomplete_conversation_creates_no_archive_files(self):
        with self.assertRaises(ValueError):self.save()
        self.assertFalse(self.directory.exists());self.assertFalse(self.index.exists())
        self.store.message('u_mary',self.sid,'user','问题正在等待回答')
        with self.assertRaises(RuntimeError):self.save()
        self.assertFalse(self.directory.exists());self.assertFalse(self.index.exists())
    def test_new_unanswered_turn_cannot_replace_previous_complete_archive(self):
        self.pair();saved=self.save();before=Path(saved['path']).read_bytes()
        self.store.message('u_mary',self.sid,'user','后续问题尚未回答')
        with self.assertRaises(RuntimeError):self.save()
        self.assertEqual(Path(saved['path']).read_bytes(),before)
    def test_session_ownership_is_checked_before_filesystem_creation(self):
        self.pair()
        with self.assertRaises(LookupError):self.save(user=dict(id='u_jack',name='jack'))
        self.assertFalse(self.directory.exists());self.assertFalse(self.index.exists())
    def test_concurrent_same_and_different_sessions_have_stable_identity(self):
        self.pair('同一分钟的同一个问题');other=self.store.new_session('u_mary')['id'];self.pair('同一分钟的同一个问题',sid=other)
        with ThreadPoolExecutor(max_workers=4) as pool:
            values=list(pool.map(lambda sid:self.save(sid=sid),[self.sid,other,self.sid,other]))
        self.assertEqual(len({value['path'] for value in values}),2);self.assertEqual(len(list(self.directory.glob('*.md'))),2)
        self.assertEqual(sum(value['created'] for value in values),2)
    def test_failed_write_leaves_no_partial_case_and_retry_uses_original_name(self):
        self.pair('写入失败后重试')
        with patch('valuable_cases.atomic_write',side_effect=PermissionError('fixture only')):
            with self.assertRaises(RuntimeError):self.save()
        self.assertEqual(list(self.directory.glob('*.md')),[])
        result=self.save();self.assertEqual(result['filename'],'202611190902写入失败后重试.md')
    def test_existing_archive_is_not_truncated_when_an_update_fails(self):
        self.pair();result=self.save();target=Path(result['path']);old=target.read_bytes();self.pair('新增问题','新增回答')
        with patch('valuable_cases.atomic_write',side_effect=PermissionError('fixture only')):
            with self.assertRaises(RuntimeError):self.save()
        self.assertEqual(target.read_bytes(),old)
    def test_export_snapshot_does_not_modify_original_business_tables(self):
        self.pair()
        with self.store.connect() as db:
            before={table:db.execute('SELECT * FROM '+table).fetchall() for table in ['sessions','messages','orders','settings']}
        self.save()
        with self.store.connect() as db:
            after={table:db.execute('SELECT * FROM '+table).fetchall() for table in before}
        self.assertEqual(before,after)
    def test_legacy_renderer_retains_existing_download_format(self):
        self.pair();snapshot=self.store.export_snapshot('u_mary',self.sid)
        old=render_session_markdown(self.user,snapshot['session'],snapshot['messages'])
        self.assertIn('prompt_tokens',old);self.assertNotIn('fixture-order',old)
        self.assertTrue(old.startswith('# 电商客服Agent 内测记录'))

class ValuableCaseHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.store=Store(self.root/'business.sqlite')
        self.directory=self.root/'cases';self.token,_=self.store.login('mary');self.other,_=self.store.login('jack')
        self.sid=self.store.new_session('u_mary')['id'];self.store.message('u_mary',self.sid,'user','双十二有哪些活动')
        self.store.message('u_mary',self.sid,'assistant','测试规则答复',trace=[dict(node='N4',usage=dict(total_tokens=100))])
        self.app=SimpleNamespace(store=self.store,config=dict(value_case_directory=str(self.directory)),lock=threading.RLock(),
            active_chat_sessions=set(),services=SimpleNamespace(state='ready'))
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.app=self.app
        self.worker=threading.Thread(target=self.server.serve_forever,daemon=True);self.worker.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):self.server.shutdown();self.server.server_close();self.worker.join(timeout=2);self.temp.cleanup()
    def request(self,path,body=None,token=None):
        headers={'Authorization':'Bearer '+(self.token if token is None else token)}
        if body is not None:headers['Content-Type']='application/json'
        request=Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
        try:
            with urlopen(request,timeout=5) as response:
                data=response.read();return response.status,json.loads(data) if response.headers.get_content_type()=='application/json' else data.decode('utf-8')
        except HTTPError as error:return error.code,json.load(error)
    def test_authenticated_save_and_legacy_export_are_both_available(self):
        code,value=self.request('/api/valuable-cases',dict(session_id=self.sid));self.assertEqual(code,200,value)
        self.assertTrue(Path(value['path']).is_file());self.assertIn('usage',Path(value['path']).read_text(encoding='utf-8'))
        code,again=self.request('/api/valuable-cases',dict(session_id=self.sid));self.assertEqual(code,200);self.assertTrue(again['replayed'])
        code,text=self.request('/api/export?id='+self.sid);self.assertEqual(code,200);self.assertIn(self.sid,text)
    def test_unauthorized_foreign_and_client_path_requests_do_not_write(self):
        for body,token,expected in [(dict(session_id=self.sid),'invalid',401),(dict(session_id=self.sid),self.other,404),
            (dict(session_id=self.sid,path=str(self.root/'elsewhere')),self.token,400),
            (dict(session_id=self.sid,user_id='u_jack'),self.token,401)]:
            code,_=self.request('/api/valuable-cases',body,token);self.assertEqual(code,expected)
        self.assertFalse(self.directory.exists());self.assertFalse((self.root/'elsewhere').exists())
    def test_busy_session_is_rejected_before_waiting_on_app_lock(self):
        self.app.active_chat_sessions.add(('u_mary',self.sid))
        with self.app.lock:code,value=self.request('/api/valuable-cases',dict(session_id=self.sid))
        self.assertEqual(code,409);self.assertIn('生成',value['error'])
        self.assertFalse(self.directory.exists())

if __name__=='__main__':unittest.main(verbosity=2)
