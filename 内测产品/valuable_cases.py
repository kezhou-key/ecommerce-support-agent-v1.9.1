"""Persist valuable conversations in a server-owned directory, independently of business data."""
import hashlib,json,os,re,sqlite3,tempfile,unicodedata
from contextlib import closing
from datetime import datetime,timezone,timedelta
from pathlib import Path
try:
    from zoneinfo import ZoneInfo
    SHANGHAI=ZoneInfo('Asia/Shanghai')
except (ImportError,KeyError):
    SHANGHAI=timezone(timedelta(hours=8),'Asia/Shanghai')

def shanghai_now():return datetime.now(timezone.utc).astimezone(SHANGHAI)

def render_session_markdown(user,session,messages,include_order=False):
    """Render every persisted turn; history windows and current UI state are not the source."""
    lines=['# 电商客服Agent 内测记录','',f'客户：{user["name"]}；会话：{session["id"]}；状态：{session["status"]}','',
        '订单、物流和业务操作均为模拟；BERT与知识检索为真实本地调用，LLM是否启用见每条记录。','']
    excluded={'content'} if include_order else {'content','order'}
    for message in messages:
        lines+=['## '+('客户' if message['role']=='user' else '客服'),'',str(message.get('content') or ''),'']
        if message['role']=='assistant':
            lines+=['```json',json.dumps({k:v for k,v in message.items() if k not in excluded},ensure_ascii=False,indent=2),'```','']
    return '\n'.join(lines)

def complete_first_question(messages):
    users=[i for i,m in enumerate(messages) if m.get('role')=='user']
    if not users or not isinstance(messages[users[0]].get('content'),str) or not messages[users[0]]['content'].strip():
        raise ValueError('请先完成至少一轮客户问答后再保存价值用例')
    last=users[-1]
    if not any(m.get('role')=='assistant' and isinstance(m.get('content'),str) and m['content'].strip() for m in messages[last+1:]):
        raise RuntimeError('当前问题尚未完成回复，请等待生成结束后保存价值用例')
    return messages[users[0]]['content']

def utf16_length(value):return len(value.encode('utf-16-le'))//2

def safe_question_name(question,max_units):
    """Keep readable Chinese while excluding Windows separators, device syntax and controls."""
    value=''.join('_' if c in '<>:"/\\|?*' or unicodedata.category(c) in ['Cc','Cf','Cs'] else c for c in str(question))
    value=re.sub(r'\s+',' ',value);value=re.sub(r'_+','_',value).strip(' ._')
    value=value or '未命名问题'
    if value.upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:value='_'+value
    value=value.encode('utf-16-le')[:max_units*2].decode('utf-16-le','ignore').rstrip(' .')
    return value or '问题'

def archive_target(root,filename):
    if not filename or Path(filename).name!=filename or any(c in filename for c in ['/', '\\', ':']):
        raise RuntimeError('价值用例索引中的文件名不合法')
    path=root/filename
    if path.is_symlink() or not path.resolve().is_relative_to(root):raise RuntimeError('价值用例路径超出保存目录')
    return path

def atomic_write(path,content):
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(prefix='.valuable-',suffix='.tmp',dir=path.parent,delete=False) as stream:
            temporary=Path(stream.name);stream.write(content);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path);temporary=None
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)

def save_valuable_case(store,user,session_id,directory,index_path,now=None):
    if not isinstance(session_id,str) or not session_id or len(session_id)>128:raise ValueError('请提供有效会话')
    # Ownership and completed-turn checks precede all archive/index filesystem writes.
    snapshot=store.export_snapshot(user['id'],session_id)
    session,messages=snapshot['session'],snapshot['messages']
    first=complete_first_question(messages)
    content=render_session_markdown(user,session,messages,include_order=True).encode('utf-8')
    content_hash=hashlib.sha256(content).hexdigest()
    root=Path(directory).expanduser().resolve();index=Path(index_path).resolve()
    # Reserve space for timestamp, suffix and extension under ordinary Windows path limits.
    name_budget=min(120,240-utf16_length(str(root))-1-12-3-16)
    if name_budget<8:raise RuntimeError('价值用例保存目录过长，请检查服务端配置')
    moment=now() if now else shanghai_now()
    if moment.tzinfo is None:raise ValueError('保存时间必须包含时区')
    moment=moment.astimezone(SHANGHAI);stamp=moment.isoformat(timespec='seconds')
    prefix=moment.strftime('%Y%m%d%H%M')+safe_question_name(first,name_budget)
    root_key=os.path.normcase(str(root));root.mkdir(parents=True,exist_ok=True);index.parent.mkdir(parents=True,exist_ok=True)
    target=None;reserved=False;changed=False;old_bytes=None
    try:
        with closing(sqlite3.connect(index,timeout=20)) as db,db:
            db.row_factory=sqlite3.Row;db.execute('BEGIN IMMEDIATE')
            db.execute('''CREATE TABLE IF NOT EXISTS valuable_case_exports(
                archive_root TEXT NOT NULL,user_id TEXT NOT NULL,session_id TEXT NOT NULL,filename TEXT NOT NULL,
                created_at TEXT NOT NULL,updated_at TEXT NOT NULL,content_sha256 TEXT NOT NULL,message_count INTEGER NOT NULL,
                PRIMARY KEY(archive_root,user_id,session_id),UNIQUE(archive_root,filename))''')
            previous=db.execute('SELECT * FROM valuable_case_exports WHERE archive_root=? AND user_id=? AND session_id=?',
                (root_key,user['id'],session_id)).fetchone()
            if previous:
                target=archive_target(root,previous['filename'])
                if target.exists():
                    old_bytes=target.read_bytes()
                    if previous['content_sha256']==content_hash and hashlib.sha256(old_bytes).hexdigest()==content_hash:
                        return dict(saved=True,created=False,updated=False,replayed=True,filename=target.name,path=str(target),
                            created_at=previous['created_at'],updated_at=previous['updated_at'],message_count=len(messages))
                filename=previous['filename'];created_at=previous['created_at']
            else:
                suffix=hashlib.sha256((user['id']+'\0'+session_id).encode()).hexdigest()[:8]
                attempt=0
                while True:
                    ending='' if attempt==0 else '_'+suffix+('' if attempt==1 else '-'+str(attempt))
                    filename=prefix+ending+'.md';target=archive_target(root,filename)
                    allocated=db.execute('SELECT 1 FROM valuable_case_exports WHERE archive_root=? AND filename=?',(root_key,filename)).fetchone()
                    if allocated:attempt+=1;continue
                    try:
                        descriptor=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(descriptor);reserved=True;break
                    except FileExistsError:attempt+=1
                created_at=stamp
            atomic_write(target,content);changed=True
            db.execute('''INSERT INTO valuable_case_exports VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(archive_root,user_id,session_id) DO UPDATE SET updated_at=excluded.updated_at,
                content_sha256=excluded.content_sha256,message_count=excluded.message_count''',
                (root_key,user['id'],session_id,filename,created_at,stamp,content_hash,len(messages)))
        return dict(saved=True,created=previous is None,updated=previous is not None,replayed=False,filename=filename,path=str(target),
            created_at=created_at,updated_at=stamp,message_count=len(messages))
    except Exception as error:
        # A failed index commit must not leave a partial update or lose the previous case.
        if target is not None:
            if changed and old_bytes is not None:atomic_write(target,old_bytes)
            elif reserved:target.unlink(missing_ok=True)
        if isinstance(error,(ValueError,RuntimeError)):raise
        raise RuntimeError('价值用例保存失败，请检查服务端目录权限并重试') from error
