"""Loopback-only internal product. No real commerce or payment endpoints."""
import argparse,json,mimetypes,re,threading,traceback,os,uuid
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,unquote
from store import Store,dumps
from services import Services,LLM,LABELS
from engine import Engine
from seed import CLOCK,SCENARIOS
from valuable_cases import render_session_markdown,save_valuable_case

ROOT=Path(__file__).resolve().parent

class App:
    def __init__(self,path=None,full=True):
        self.config=json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
        for key in ('intent_model_root','rag_root','knowledge_source','value_case_directory'):
            self.config[key]=str((ROOT / self.config[key]).resolve())
        self.config['knowledge_sources']=[str((ROOT / p).resolve()) for p in self.config['knowledge_sources']]
        backend=Services
        if not full:
            from demo_services import DemoServices
            backend=DemoServices
        self.store=Store(path or ROOT/'data'/'customer_lab.sqlite')
        self.services=backend(self.config,Path(path).parent if path else ROOT/'data');self.engine=Engine(self.store,self.services)
        self.lock=threading.RLock();self.instance=uuid.uuid4().hex;self.active_chat_sessions=set()

class Handler(BaseHTTPRequestHandler):
    server_version='KK-Agent-Lab/1.9.1'
    def log_message(self,*args):pass
    def respond(self,status,value,kind='application/json; charset=utf-8',filename=None):
        body=value if isinstance(value,bytes) else dumps(value).encode('utf-8')
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        if filename:self.send_header('Content-Disposition','attachment; filename='+filename)
        self.end_headers();self.wfile.write(body)
    def body(self):
        size=int(self.headers.get('Content-Length','0'))
        if size>30000:raise ValueError('请求过大')
        if 'application/json' not in self.headers.get('Content-Type',''):raise ValueError('请使用JSON请求')
        value=json.loads(self.rfile.read(size) or b'{}')
        if not isinstance(value,dict):raise ValueError('请求格式不正确')
        return value
    def do_GET(self):self.dispatch(False)
    def do_POST(self):self.dispatch(True)
    def dispatch(self,post):
        app=self.server.app
        try:
            host=self.headers.get('Host','').split(':')[0]
            if host not in ['127.0.0.1','localhost']:raise PermissionError('仅允许本机访问')
            origin=self.headers.get('Origin')
            if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise PermissionError('不允许跨站请求')
            url=urlsplit(self.path);path=unquote(url.path);query=parse_qs(url.query)
            if path=='/health':return self.respond(200,dict(app='kk-agent-lab',version='1.9.1',mode=getattr(app.services,'mode','full'),status=app.services.state,pid=os.getpid(),instance=app.instance,directory=str(ROOT)))
            if path=='/api/login' and post:
                body=self.body();token,user=app.store.login(body.get('user',''))
                return self.respond(200,dict(token=token,user=user))
            if path.startswith('/api/'):
                token=self.headers.get('Authorization','').removeprefix('Bearer ');user=app.store.authenticate(token);uid=user['id']
                if any(k in query for k in ['user_id','uid']):raise PermissionError('客户身份只由后端登录令牌决定')
                body=self.body() if post else {}
                if 'user_id' in body or 'uid' in body:raise PermissionError('不能通过请求修改客户归属')
                if path=='/api/valuable-cases' and post:
                    if set(body)!={'session_id'} or not isinstance(body.get('session_id'),str):raise ValueError('仅允许提交要保存的会话ID')
                    if (uid,body['session_id']) in getattr(app,'active_chat_sessions',set()):raise RuntimeError('当前会话正在生成回复，请等待完成后保存价值用例')
                with app.lock:
                    if path=='/api/bootstrap':
                        return self.respond(200,dict(user=user,users=app.store.users(),orders=app.store.orders(uid),sessions=app.store.sessions(uid),
                            memory=app.store.memory(uid),scenarios=SCENARIOS,status=app.services.status(),llm=app.engine.llm_status(),
                            simulation_time=CLOCK.isoformat(),settings=app.store.get_settings(),labels=LABELS))
                    if path=='/api/status':return self.respond(200,dict(**app.services.status(),llm=app.engine.llm_status()))
                    if path=='/api/orders' and not post:return self.respond(200,dict(orders=app.store.orders(uid)))
                    if path.startswith('/api/orders/') and not post:return self.respond(200,dict(order=app.store.order(uid,path.rsplit('/',1)[-1])))
                    if path=='/api/sessions':
                        if post:return self.respond(200,dict(session=app.store.new_session(uid)))
                        return self.respond(200,dict(sessions=app.store.sessions(uid)))
                    if path=='/api/session':
                        sid=body.get('session_id') if post else query.get('id',[''])[0]
                        return self.respond(200,dict(session=app.store.session(uid,sid),messages=app.store.messages(uid,sid)))
                    if path=='/api/chat' and post:
                        active=getattr(app,'active_chat_sessions',None)
                        if active is None:active=set();app.active_chat_sessions=active
                        key=(uid,body.get('session_id'));active.add(key)
                        try:return self.respond(200,app.engine.chat(user,body.get('session_id'),body.get('text'),body.get('order_id')))
                        finally:active.discard(key)
                    if path=='/api/handoff' and post:return self.respond(200,app.engine.request_handoff(user,body.get('session_id'),body.get('offer_id'),body.get('issue_description','')))
                    if path=='/api/bind-order' and post:
                        return self.respond(200,app.engine.bind_order(user,body.get('session_id'),body.get('order_id')))
                    if path=='/api/prepare-action' and post:
                        if body.get('kind') not in ['return','cancel','address']:raise ValueError('不支持的业务操作')
                        return self.respond(200,app.engine.prepare_action(user,body.get('session_id'),body.get('order_id'),body['kind']))
                    if path=='/api/actions' and post:return self.respond(200,app.engine.action(user,body.get('session_id'),body.get('action_id'),body.get('confirmed') is True,body.get('address','')))
                    if path=='/api/end' and post:return self.respond(200,dict(session=app.store.end_session(uid,body.get('session_id'),body.get('outcome','resolved')),memory=app.store.memory(uid)))
                    if path=='/api/tick':return self.respond(200,app.engine.tick(user,body.get('session_id') if post else query.get('id',[''])[0],body.get('advance',0)))
                    if path=='/api/metrics':return self.respond(200,dict(metrics=app.store.metrics(uid),tickets=app.store.tickets(uid),memory=app.store.memory(uid)))
                    if path=='/api/feedback' and post:
                        app.store.feedback(uid,body.get('message_id'),body.get('rating'),body.get('expected_intent'),body.get('note',''));return self.respond(200,dict(saved=True))
                    if path=='/api/settings':
                        if post:app.store.settings(body)
                        return self.respond(200,dict(settings=app.store.get_settings(),llm=app.engine.llm_status()))
                    if path=='/api/valuable-cases' and post:
                        directory=app.config.get('value_case_directory') or ROOT.parent/'内部测试价值用例'
                        return self.respond(200,save_valuable_case(app.store,user,body['session_id'],directory,
                            app.store.path.parent/'value_case_exports.sqlite'))
                    if path=='/api/export':
                        sid=query.get('id',[''])[0];snapshot=app.store.export_snapshot(uid,sid)
                        text=render_session_markdown(user,snapshot['session'],snapshot['messages'])
                        return self.respond(200,text.encode(),'text/markdown; charset=utf-8','session-'+sid+'.md')
                return self.respond(404,dict(error='接口不存在'))
            if post:return self.respond(404,dict(error='接口不存在'))
            relative='index.html' if path=='/' else path.lstrip('/')
            static=(ROOT/'static'/relative).resolve()
            if not static.is_relative_to((ROOT/'static').resolve()) or not static.is_file():return self.respond(404,dict(error='页面不存在'))
            kind=mimetypes.guess_type(static.name)[0] or 'application/octet-stream'
            return self.respond(200,static.read_bytes(),kind+'; charset=utf-8' if kind.startswith(('text/','application/javascript')) else kind)
        except PermissionError as error:self.respond(401,dict(error=str(error)))
        except LookupError as error:self.respond(404,dict(error=str(error)))
        except (ValueError,TypeError,KeyError) as error:self.respond(400,dict(error=str(error)))
        except RuntimeError as error:self.respond(409,dict(error=str(error)))
        except Exception:
            # Input, secrets and provider response bodies are never printed.
            self.respond(500,dict(error='服务处理异常，请查看测试台状态或重新新建会话'))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int);parser.add_argument('--data',type=Path)
    parser.add_argument('--full', action='store_true', help='Use local BERT + BGE + Qdrant assets')
    args=parser.parse_args()
    app=App(args.data,full=args.full);port=args.port or app.config['port'];server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.app=app
    print(f'KK Agent Lab http://127.0.0.1:{port}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:app.services.close();server.server_close()
if __name__=='__main__':main()
