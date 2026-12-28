import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import json,launch,urllib.request as http
from pathlib import Path
W=launch.W
sizes={launch.MODEL:563036064,launch.PROJECTOR:115923616}
local={}
for file,n in sizes.items():
    p=W/'model'/file
    local[file]={'expected':n,'assembled':p.stat().st_size if p.exists() else 0,'pieces':sum(x.stat().st_size for x in (W/'parts-ggml').glob(file+'.[0-9]*'))}
flag=dict(ram_mib=launch.available(),docker_digest=(W/'docker.digest').exists(),native=(W/'native'/'llama-server.exe').exists(),weights=local)
for f in ('proxy.pid','llama.pid'):
    if (W/f).exists():flag[f]=(W/f).read_text()
if 'proxy.pid' in flag or 'llama.pid' in flag:
    try:
        req=http.build_opener(http.ProxyHandler({}))
        with req.open('http://127.0.0.1:18089/health',timeout=3) as h:flag['server']=json.load(h)
    except Exception as e:flag['unavailable']=type(e).__name__
print(json.dumps(flag))
