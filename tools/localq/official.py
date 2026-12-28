import urllib.request as u
import json,os,hashlib,time,re
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
BASE='https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF/resolve/1c0b5292de5ccd62235595d1557c0d70d46c3d9d/'
FILES={'Qwen3.5-0.8B-Q4_0.gguf':(563036064,'57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf'),'mmproj-Qwen3.5-0.8B-Q8_0.gguf':(115923616,'6c956be1be0cedf25f0c0452c0ec3d084608a5207ffca064f28ced88ace4d84d')}
OUT=Path('model');OUT.mkdir(exist_ok=True)
TMP=Path('parts-ggml');TMP.mkdir(exist_ok=True)
BLK=8<<20
def fetch(name,start,size):
  total=FILES[name][0]
  part=TMP/f'{name}.{start}'
  part.touch(exist_ok=True)
  for i in range(12):
    offset=part.stat().st_size
    if offset==size:return part
    if offset>size:raise RuntimeError('part size')
    a,b=start+offset,start+size-1
    try:
      req=u.Request(BASE+name,headers={'Range':f'bytes={a}-{b}','User-Agent':'LocalRUA/1'})
      with u.urlopen(req,timeout=32) as res:
        if res.status!=206 or res.getheader('Content-Range')!=f'bytes {a}-{b}/{total}':
          print('bad range',res.status,res.getheader('Content-Range'));raise ValueError('range')
        with part.open('ab') as fh:
          while buf:=res.read(65536):fh.write(buf)
      if part.stat().st_size==size:
        print('complete',name,start,size,time.strftime('%H:%M:%S'),flush=True);return part
    except Exception as e:print('retry',name,start,i,type(e).__name__,getattr(e,'code',None),flush=True)
    time.sleep(min(7,2**i))
  raise RuntimeError((name,start))
with ThreadPoolExecutor(10) as tp:
  todo={}
  for name,(total,h) in FILES.items():
    todo[name]=[tp.submit(fetch,name,s,min(BLK,total-s)) for s in range(0,total,BLK)]
  for name,(total,h) in FILES.items():
    dest=OUT/name
    hasher=hashlib.sha256()
    temp=TMP/(name+'.joined')
    with temp.open('wb') as out:
      for f in todo[name]:
        data=f.result().read_bytes()
        hasher.update(data);out.write(data)
    if hasher.hexdigest()!=h or temp.stat().st_size!=total:raise ValueError('invalid digest')
    temp.replace(dest)
    print('verified',name,h,flush=True)
