import hashlib,json,secrets,sqlite3,time,uuid
from contextlib import contextmanager
from datetime import datetime,timedelta
from pathlib import Path
from seed import fixtures,CLOCK,TZ,stamp
from llm_config import defaults,validate_setting,LEGACY_KEYS
from credentials import CredentialStore
import dialogue_state as dialogue

def dumps(value):return json.dumps(value,ensure_ascii=False,allow_nan=False)
def identifier(prefix):return prefix+uuid.uuid4().hex[:12].upper()

class Store:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.credentials=CredentialStore(self.path.parent/'credentials')
        with self.connect() as db:
            db.executescript('''PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,name TEXT UNIQUE,body TEXT);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS orders_owner ON orders(user_id);
CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,user_id TEXT,expires REAL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,user_id TEXT,status TEXT,state TEXT,created_at REAL,last_input REAL);
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,session_id TEXT,user_id TEXT,role TEXT,body TEXT,created REAL);
CREATE TABLE IF NOT EXISTS memories(user_id TEXT PRIMARY KEY,body TEXT,updated REAL);
CREATE TABLE IF NOT EXISTS tickets(id TEXT PRIMARY KEY,user_id TEXT,order_id TEXT,kind TEXT,body TEXT,created REAL);
CREATE TABLE IF NOT EXISTS feedback(id TEXT PRIMARY KEY,user_id TEXT,message_id TEXT,rating TEXT,expected_intent TEXT,note TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,body TEXT);''')
            if not db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
                users,orders=fixtures()
                db.executemany('INSERT INTO users VALUES(?,?,?)',[(u['id'],u['name'],dumps(u)) for u in users])
                db.executemany('INSERT INTO orders VALUES(?,?,?)',[(o['id'],o['user_id'],dumps(o)) for o in orders])
        self.migrate_llm_settings()

    def migrate_llm_settings(self):
        with self.connect() as db:
            entries={r['key']:json.loads(r['body']) for r in db.execute('SELECT key,body FROM settings')}
            if entries.get('llm_config_schema_version')==2:return
            # A previously configured shared endpoint migrates to N4 only.
            # Never silently route N1/N2 to the old answer credentials/model.
            legacy_configured=bool(entries.get('llm_base_url') or entries.get('llm_model'))
            if legacy_configured:
                for key in LEGACY_KEYS:
                    target='answer_'+key
                    if key in entries and target not in entries:db.execute('INSERT INTO settings VALUES(?,?)',(target,dumps(entries[key])))
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('llm_config_schema_version','2'))

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=20);db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()

    def users(self):
        with self.connect() as db:return [json.loads(r[0]) for r in db.execute('SELECT body FROM users ORDER BY name')]
    def login(self,name):
        with self.connect() as db:
            row=db.execute('SELECT id,body FROM users WHERE name=?',(name,)).fetchone()
            if not row:raise ValueError('请选择 jack、tom 或 mary')
            token=secrets.token_urlsafe(32);db.execute('INSERT INTO tokens VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),row['id'],time.time()+8*3600))
            return token,json.loads(row['body'])
    def authenticate(self,token):
        with self.connect() as db:
            row=db.execute('SELECT u.body FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.hash=? AND t.expires>?',
                (hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone()
        if not row:raise PermissionError('登录状态已失效，请重新选择测试客户')
        return json.loads(row[0])
    def orders(self,uid):
        with self.connect() as db:return [json.loads(r[0]) for r in db.execute('SELECT body FROM orders WHERE user_id=? ORDER BY rowid',(uid,))]
    def order(self,uid,oid):
        with self.connect() as db:row=db.execute('SELECT body FROM orders WHERE id=? AND user_id=?',(oid,uid)).fetchone()
        if not row:raise LookupError('未找到你名下的该订单，请检查订单号')
        return json.loads(row[0])
    def save_order(self,uid,order):
        with self.connect() as db:
            if db.execute('UPDATE orders SET body=? WHERE id=? AND user_id=?',(dumps(order),order['id'],uid)).rowcount!=1:raise PermissionError('订单无访问权限')
    def memory(self,uid):
        with self.connect() as db:row=db.execute('SELECT * FROM memories WHERE user_id=?',(uid,)).fetchone()
        if not row or time.time()-row['updated']>30*86400:return None
        return json.loads(row['body'])
    def new_session(self,uid):
        sid=identifier('SS');state=dict(current_intent=None,slots={},followup_rounds=0,awaiting_order=False,
            pending_intents=[],history=[],node_trace=[],rag_cache={},outcome='ongoing',memory=self.memory(uid),important_orders=[],
            pending_action=None,emotion='中性',timeout_stage=0)
        dialogue.ensure(state)
        now=time.time()
        with self.connect() as db:db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?)',(sid,uid,'ongoing',dumps(state),now,now))
        return self.session(uid,sid)
    def session(self,uid,sid):
        with self.connect() as db:
            row=db.execute('SELECT * FROM sessions WHERE id=? AND user_id=?',(sid,uid)).fetchone()
            if not row:raise LookupError('会话不存在或不属于当前测试客户')
            value=dict(row);value['state']=json.loads(value['state'])
            if value['state'].get('dialogue_state_version')!=dialogue.VERSION:
                dialogue.ensure(value['state'])
                # A schema upgrade must not count as a new customer input.
                db.execute('UPDATE sessions SET state=? WHERE id=? AND user_id=?',(dumps(value['state']),sid,uid))
        return value
    def sessions(self,uid):
        with self.connect() as db:found=db.execute('SELECT id,status,state,created_at,last_input FROM sessions WHERE user_id=? ORDER BY created_at DESC LIMIT 40',(uid,)).fetchall()
        result=[]
        for row in found:
            v=dict(row);state=json.loads(v.pop('state'));v['title']=next((x['content'][:22] for x in state['history'] if x['role']=='user'),'新测试会话');v['intent']=state['current_intent'];result.append(v)
        return result
    def update_session(self,uid,session,user_input=True):
        with self.connect() as db:
            db.execute('UPDATE sessions SET state=?,status=?,last_input=? WHERE id=? AND user_id=?',
                (dumps(session['state']),session['status'],time.time() if user_input else session['last_input'],session['id'],uid))
    def messages(self,uid,sid):
        self.session(uid,sid)
        with self.connect() as db:return [json.loads(r[0]) for r in db.execute('SELECT body FROM messages WHERE session_id=? AND user_id=? ORDER BY rowid',(sid,uid))]
    def export_snapshot(self,uid,sid):
        """Read one owned conversation atomically without migrating or modifying business state."""
        with self.connect() as db:
            db.execute('BEGIN')
            row=db.execute('SELECT * FROM sessions WHERE id=? AND user_id=?',(sid,uid)).fetchone()
            if not row:raise LookupError('会话不存在或不属于当前测试客户')
            session=dict(row);session['state']=json.loads(session['state'])
            messages=[json.loads(r[0]) for r in db.execute('SELECT body FROM messages WHERE session_id=? AND user_id=? ORDER BY rowid',(sid,uid))]
        return dict(session=session,messages=messages)
    def message(self,uid,sid,role,content,**extra):
        result=dict(id=identifier('M'),role=role,content=content,time=datetime.now(TZ).isoformat(timespec='seconds'),**extra)
        with self.connect() as db:db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(result['id'],sid,uid,role,dumps(result),time.time()))
        return result
    def end_session(self,uid,sid,outcome):
        if outcome not in ['resolved','closed','transferred','timed_out']:raise ValueError('无效会话状态')
        session=self.session(uid,sid)
        if session['status']!='ongoing':return session
        state=session['state'];state['outcome']=outcome;session['status']=outcome
        intents=state.get('intent_counts',{});old=self.memory(uid) or {}
        for key,val in old.get('intent_counts',{}).items():intents[key]=intents.get(key,0)+val
        current_orders=state.get('important_orders',[])
        key_orders=list(dict.fromkeys(current_orders+old.get('key_orders',[])))[:6]
        summary='；'.join(f'{x["role"]}：{x["content"][:40]}' for x in state['history'][-4:])[:160]
        memory=dict(summary=summary,intent_counts=intents,frequent_intents=sorted(intents,key=intents.get,reverse=True)[:3],
            key_orders=key_orders,last_session_id=sid,updated_at=datetime.now(TZ).isoformat(timespec='seconds'),expires_days=30,
            summary_source='规则摘要',preferences=old.get('preferences',{}))
        with self.connect() as db:db.execute('INSERT OR REPLACE INTO memories VALUES(?,?,?)',(uid,dumps(memory),time.time()))
        self.update_session(uid,session,False);return session
    def ticket(self,uid,oid,kind,body):
        if oid:self.order(uid,oid)
        item=dict(id=identifier('TK'),kind=kind,user_id=uid,order_id=oid,created_at=stamp(CLOCK),status='待处理',**body)
        with self.connect() as db:db.execute('INSERT INTO tickets VALUES(?,?,?,?,?,?)',(item['id'],uid,oid,kind,dumps(item),time.time()))
        return item
    def tickets(self,uid):
        with self.connect() as db:return [json.loads(r[0]) for r in db.execute('SELECT body FROM tickets WHERE user_id=? ORDER BY created DESC',(uid,))]
    def feedback(self,uid,message_id,rating,expected=None,note=''):
        if rating not in ['up','down']:raise ValueError('评分无效')
        with self.connect() as db:
            message=db.execute('SELECT role FROM messages WHERE id=? AND user_id=?',(message_id,uid)).fetchone()
            if not message or message['role']!='assistant':raise PermissionError('只能评价当前客户的客服消息')
            old=db.execute('SELECT id FROM feedback WHERE user_id=? AND message_id=?',(uid,message_id)).fetchone()
            fid=old[0] if old else identifier('FB')
            db.execute('INSERT OR REPLACE INTO feedback VALUES(?,?,?,?,?,?)',(fid,uid,message_id,rating,expected,str(note)[:1000]))
    def get_settings(self):
        values=defaults()
        with self.connect() as db:rows=db.execute('SELECT key,body FROM settings').fetchall()
        values.update({r['key']:json.loads(r['body']) for r in rows if r['key'] in values});return values
    def settings(self,values):
        values=dict(values);api_keys=values.pop('api_keys',{})
        for key,value in values.items():validate_setting(key,value)
        prepared=self.credentials.prepare(api_keys)
        previous=self.credentials.snapshot() if prepared is not None else None
        try:
            with self.connect() as db:
                for key,value in values.items():
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,dumps(value)))
                if prepared is not None:self.credentials.restore(prepared)
        except Exception:
            if prepared is not None and self.credentials.snapshot()!=previous:self.credentials.restore(previous)
            raise
        return self.get_settings()
    def metrics(self,uid):
        with self.connect() as db:
            sessions=[dict(r) for r in db.execute('SELECT status,created_at,last_input FROM sessions WHERE user_id=?',(uid,))]
            messages=[json.loads(r[0]) for r in db.execute("SELECT body FROM messages WHERE user_id=? AND role='assistant'",(uid,))]
            feedback=[dict(r) for r in db.execute('SELECT rating FROM feedback WHERE user_id=?',(uid,))]
        n=len(sessions);closed=[s for s in sessions if s['status']!='ongoing'];c=len(closed)
        return dict(sessions=n,closed_sessions=c,messages=len(messages),resolved=sum(s['status']=='resolved' for s in sessions),
            transferred=sum(s['status']=='transferred' for s in sessions),timed_out=sum(s['status']=='timed_out' for s in sessions),
            active=sum(s['status']=='ongoing' for s in sessions),positive_feedback=sum(f['rating']=='up' for f in feedback),feedback_count=len(feedback),
            average_latency_ms=round(sum(m.get('latency_ms',0) for m in messages)/len(messages),1) if messages else None,
            intent_counts=dict(__import__('collections').Counter(m.get('intent','chitchat') for m in messages)),
            llm_calls=sum(m.get('response_source')=='llm' for m in messages),
            fast_llm_calls=len({t['llm_call']['call_id'] for m in messages for t in m.get('trace',[]) if t.get('llm_call',{}).get('actual_called') and t['llm_call'].get('role')=='fast'}),
            answer_llm_calls=len({t['llm_call']['call_id'] for m in messages for t in m.get('trace',[]) if t.get('llm_call',{}).get('actual_called') and t['llm_call'].get('role')=='answer'}),
            cache_hits=sum(m.get('cache_mode') in ['direct','rerank'] for m in messages))
