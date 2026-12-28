"""Load the checked-out contestant. Legacy bench.* pilots and vendor/ are NOT used."""
import json, os, subprocess, sys, time, base64, urllib.request, urllib.error
from pathlib import Path
from . import jail
from .provider import canonical, digest, NoRedirect, OPTIONS

ROOT = Path(os.environ['RUA_HOME']).resolve(strict=True)
def git(*args):
    return subprocess.check_output(['git','-C',str(ROOT),*args],text=True).strip()

def sources():
    names = git('ls-files', 'agent_harness/agent', 'agent_harness/contracts',
                'agent_harness/runtime','agent_harness/manipulation','training/counterfactual.py')
    files = {}
    for name in names.splitlines():
        if not name.endswith('.py'): continue
        path = (ROOT / name).resolve(strict=True)
        if path.relative_to(ROOT).as_posix()!=name:
            raise ValueError('noncanonical module')
        files[name]=path.read_text(encoding='utf8')
    return files

def verify():
    pin = git('rev-parse','HEAD')
    expected = Path(__file__).with_name('rua.lock').read_text().strip()
    if pin != expected or git('status','--porcelain','--','agent_harness','training'):
        raise ValueError('need clean RUA checkout at '+expected)
    return pin

sys.path.insert(0,str(ROOT))
from agent_harness.manipulation import rig, prompts, protocol, reason, rgb, recovery
from agent_harness.manipulation.arm import Arm
for module in (rig, prompts, protocol, reason, rgb, recovery, recovery.clone_verifier):
    Path(module.__file__).resolve().relative_to(ROOT)

def bundle(profile):
    if profile not in rig.PROFILES: raise ValueError('invalid calibration')
    # RGB/OSC run as shared trusted transforms. No simulator or key in guest.
    code={k:v for k,v in sources().items() if k.rsplit('/',1)[-1] not in
          {'rgb.py','vision.py','arm.py','prompts.py'}}
    code['guest.py']=('from agent_harness.manipulation import episode,rig\n'
                      'def main():\n    rig.configure('+repr(profile)+')\n    episode.main()\n')
    return dict(code=code, entry='guest')

def probe(folder):
    data=bundle('floor')
    data['entry']='probe'
    a=jail.PROBE.index('=={"agent_harness"')
    b=jail.PROBE.index('\n',a)
    data['code']['probe.py']=jail.PROBE[:a]+'=={"agent_harness","training","guest.py","probe.py"}'+jail.PROBE[b:]
    checks=[]
    for i in range(2):
        client=jail.Jail(data,folder/f'attest-{time.time_ns()}-{i}.err')
        try:
            out=client.recv()
            if not out or not all(x is True for x in out.values()) or client.p.wait(5)!=0:
                raise RuntimeError('guest probe failed '+str(out))
            checks.append(dict(checks=out,runtime=client.ready))
        finally:client.close()
    return checks

SETTINGS={**OPTIONS,'max_tokens':600}
def body(stage,payload,images,repair):
    if [digest(i) for i in images] != payload['view']['data']['images']:
        raise ValueError('image mismatch')
    msgs=[dict(type='text',text=canonical(payload))]
    for im in images:
        msgs.append(dict(type='image_url',image_url=dict(url='data:image/png;base64,'+base64.b64encode(im).decode())))
    system=prompts.PROMPTS[stage]+(prompts.REPAIR if repair else '')
    return canonical(dict(**SETTINGS,messages=[dict(role='system',content=system),dict(role='user',content=msgs)])).encode()

def request(key,endpoint,payload=None):
    if endpoint not in ('user/balance','v1/chat/completions','models'):raise ValueError('endpoint')
    req=urllib.request.Request('https://api.deepseek.com/'+endpoint,data=payload,
           headers={'Content-Type':'application/json','Authorization':'Bearer '+key})
    for i in range(5):
        try:
            with urllib.request.build_opener(NoRedirect).open(req,timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429,500,502,503,504) or i==4:
                raise RuntimeError('DeepSeek HTTP '+str(e.code)) from None
        except (urllib.error.URLError,TimeoutError,ConnectionError):
            if i==4:raise RuntimeError('network unavailable') from None
        time.sleep(2**i)

def balance(key):
    result=request(key,'user/balance')
    return float(next(b['total_balance'] for b in result['balance_infos'] if b['currency']=='CNY'))

def model(key):
    match=next(m for m in request(key,'models')['data'] if m['id']==SETTINGS['model'])
    if '4.1' not in match['name'] or 'image' not in match['input_modalities']:
        raise RuntimeError('hosted model has changed')
    return dict(id=match['id'],name=match['name'],badge=match.get('client_metadata',{}).get('deepseek-harness',{}).get('badge',{}).get('text'))

def query(key,payload):
    start=time.monotonic()
    result=request(key,'v1/chat/completions',payload)
    model_id=result['model']
    if model_id!=SETTINGS['model'] and not ('4.1' in model_id and 'flash' in model_id.lower()):
        raise RuntimeError('unexpected model')
    raw=result['choices'][0]['message']['content']
    if not isinstance(raw,str) or key in raw: raise ValueError('unsafe output')
    return dict(raw=raw,model=model_id,usage=result['usage'],api_ms=round(1000*(time.monotonic()-start)))
