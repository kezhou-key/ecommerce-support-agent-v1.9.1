"""Date/counter naming, in the requested project report directory by default."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

CHINA_TZ = timezone(timedelta(hours=8))

def now_local():
    return datetime.now(CHINA_TZ)

def reserve_report(directory, date=None):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    day=date or now_local().strftime('%Y-%m-%d')
    pattern=re.compile(re.escape(day)+r'_第(\d+)次测试\.md$')
    existing=[int(m.group(1)) for p in directory.iterdir() if (m:=pattern.fullmatch(p.name))]
    count=max(existing,default=0)+1
    while True:
        path=directory/f'{day}_第{count:02d}次测试.md'
        try:
            with path.open('x',encoding='utf-8') as stream:
                stream.write('# 测试进行中\n\n测试入口已启动，完成或阻塞时会更新本文件。\n')
            return path,count
        except FileExistsError:
            count+=1
