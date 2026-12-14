"""Role-specific model settings. No API key values are stored here or in SQLite."""
import re
from urllib.parse import urlsplit

ROLE_NAMES={'fast':'快速LLM','answer':'回答LLM'}
INTENTS=('refund_progress','return_consult','logistics','promo_1111','transfer_human','chitchat')
LEGACY_KEYS=('llm_base_url','llm_model','llm_key_env','llm_enabled')

def defaults():
    values=dict(intent_threshold=.95,rag_threshold=.5)
    for role in ROLE_NAMES:
        values.update({f'{role}_llm_provider':'',f'{role}_llm_base_url':'',f'{role}_llm_model':'',
            f'{role}_llm_key_env':f'CS_AGENT_{role.upper()}_API_KEY',f'{role}_llm_enabled':True,
            f'{role}_llm_timeout':3 if role=='fast' else 10,f'{role}_llm_max_tokens':512 if role=='fast' else 800,
            f'{role}_llm_temperature':0 if role=='fast' else .2})
    return values

def role_config(settings,role):
    if role not in ROLE_NAMES:raise ValueError('LLM角色必须为fast或answer')
    prefix=role+'_llm_';return {key[len(prefix):]:value for key,value in settings.items() if key.startswith(prefix)}

def validate_setting(key,value):
    if key not in defaults():raise ValueError('不支持的设置字段；请使用快速LLM或回答LLM的独立配置')
    if key in ['intent_threshold','rag_threshold'] or key.endswith('_temperature'):
        maximum=2 if key.endswith('_temperature') else 1
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=value<=maximum:raise ValueError('阈值或温度超出允许范围')
    elif key.endswith('_enabled'):
        if not isinstance(value,bool):raise ValueError('启用状态必须为布尔值')
    elif key.endswith('_timeout'):
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not 1<=value<=30:raise ValueError('模型超时须在1至30秒之间')
    elif key.endswith('_max_tokens'):
        if isinstance(value,bool) or not isinstance(value,int) or not 64<=value<=16384:raise ValueError('最大输出token须为64至16384之间的整数')
    else:
        if not isinstance(value,str) or len(value)>500:raise ValueError('配置须为500字符以内的文本')
        if key.endswith('_key_env') and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:API_KEY|TOKEN)',value):raise ValueError('请使用以API_KEY或TOKEN结尾的专用密钥环境变量名')
        if key.endswith('_base_url') and value:
            url=urlsplit(value)
            if not url.hostname or (url.scheme!='https' and not (url.scheme=='http' and url.hostname in ['127.0.0.1','localhost','::1'])):raise ValueError('接口须使用HTTPS或本机HTTP地址')
            if url.username or url.password or url.query or url.fragment:raise ValueError('请填写不含凭据、查询参数或片段的接口地址；密钥通过环境变量读取')
