"""User-bound Windows DPAPI storage for two local workbench API keys."""
import base64,ctypes,json,os,tempfile
from ctypes import wintypes
from pathlib import Path

ROLES={'fast','answer'}

class CredentialError(RuntimeError):pass


def protect(data,role,decrypt=False):
    if os.name!='nt':raise CredentialError('工作台密钥加密保存需要Windows；此环境可继续使用环境变量')
    class Blob(ctypes.Structure):
        _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.c_void_p)]
    def blob(value):
        buffer=ctypes.create_string_buffer(value)
        return buffer,Blob(len(value),ctypes.cast(buffer,ctypes.c_void_p))
    source_buffer,source=blob(data)
    entropy_buffer,entropy=blob(('kk-agent-lab:llm-key:'+role).encode())
    output=Blob();crypto=ctypes.WinDLL('crypt32',use_last_error=True)
    local=ctypes.WinDLL('kernel32',use_last_error=True)
    local.LocalFree.argtypes=[ctypes.c_void_p];local.LocalFree.restype=ctypes.c_void_p
    if decrypt:
        function=crypto.CryptUnprotectData
        function.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        args=(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(output))
    else:
        function=crypto.CryptProtectData
        function.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        args=(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(output))
    function.restype=wintypes.BOOL
    if not function(*args):raise CredentialError('本机密钥无法加密或解密，请用当前Windows用户重新保存；错误码'+str(ctypes.get_last_error()))
    try:return ctypes.string_at(output.pbData,output.cbData)
    finally:local.LocalFree(output.pbData)


class CredentialStore:
    def __init__(self,directory):self.path=Path(directory)/'llm_keys.dpapi.json'
    def snapshot(self):return self.path.read_bytes() if self.path.exists() else None
    def data(self):
        saved=self.snapshot()
        if saved is None:return dict(version=1,keys={})
        try:
            if len(saved)>40000:raise ValueError()
            body=json.loads(saved)
            if body.get('version')!=1 or not isinstance(body.get('keys'),dict) or set(body['keys'])-ROLES:raise ValueError()
            if any(not isinstance(value,str) for value in body['keys'].values()):raise ValueError()
            return body
        except Exception:raise CredentialError('本机加密密钥文件损坏，请恢复备份后重试') from None
    def read(self,role):
        if role not in ROLES:raise ValueError('不支持的密钥角色')
        encoded=self.data()['keys'].get(role)
        if not encoded:return ''
        try:return protect(base64.b64decode(encoded,validate=True),role,True).decode('utf-8')
        except Exception:raise CredentialError('本机密钥无法解密，请用当前Windows用户重新保存') from None
    def prepare(self,updates):
        if not isinstance(updates,dict) or set(updates)-ROLES:raise ValueError('密钥须按快速或回答模型分别配置')
        clean={}
        for role,value in updates.items():
            if not isinstance(value,str):raise ValueError('API密钥须为文本')
            value=value.strip()
            if not value:continue
            if not 8<=len(value)<=4096 or any(c.isspace() or ord(c)<32 for c in value):raise ValueError('API密钥长度或格式不正确')
            clean[role]=value
        if not clean:return None
        body=self.data()
        for role,value in clean.items():body['keys'][role]=base64.b64encode(protect(value.encode(),role)).decode()
        return json.dumps(body,separators=(',',':')).encode()
    def restore(self,saved):
        if saved is None:
            if self.path.exists():self.path.unlink()
            return
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix='.key-',suffix='.tmp',dir=self.path.parent)
        try:
            with os.fdopen(fd,'wb') as file:
                file.write(saved);file.flush();os.fsync(file.fileno())
            os.replace(name,self.path)
        finally:
            if os.path.exists(name):os.unlink(name)
