"""Run pinned, hash-checked image-text model in a local, single-process worker."""
from pathlib import Path
import os,sys,subprocess as sp,shutil,hashlib,socket,time,ctypes,json

W=Path(__file__).resolve().parent
if W.drive.lower()!='d:' or W.name!='localq':raise RuntimeError('D-only')
os.chdir(W)
NAME='rua-localq-0800-v1'
MODEL='Qwen3.5-0.8B-Q4_0.gguf'
PROJECTOR='mmproj-Qwen3.5-0.8B-Q8_0.gguf'
def verify(path,sha):
    with Path(path).open('rb') as fd: actual=hashlib.file_digest(fd,'sha256').hexdigest()
    if actual!=sha:raise ValueError('invalid file: '+str(path))
def env():
    e={k:os.environ[k] for k in ('SystemRoot','WINDIR','COMSPEC','PATHEXT','PROCESSOR_ARCHITECTURE','NUMBER_OF_PROCESSORS') if k in os.environ}
    e.update({k:str(W) for k in ['TEMP','TMP','TMPDIR','HOME','USERPROFILE','LOCALAPPDATA','APPDATA','HF_HOME','XDG_CACHE_HOME','LLAMA_CACHE']})
    e.update(PATH=str(W/'native')+';'+e['SystemRoot']+'\\System32', DOCKER_CONFIG=str(W/'dockercfg'),PYTHONDONTWRITEBYTECODE='1',HF_HUB_OFFLINE='1',OMP_NUM_THREADS='3')
    return e
def docker():
    path=shutil.which('docker.exe')
    if not path:path=r'C:\Program Files\Docker\Docker\resources\bin\docker.exe'
    return [path,'-H','npipe:////./pipe/dockerDesktopLinuxEngine']
def background(argv,name):
    with open(name+'.stdout','ab') as out,open(name+'.stderr','ab') as err:
        p=sp.Popen(argv,stdin=sp.DEVNULL,stdout=out,stderr=err,env=env(),cwd=W,creationflags=sp.CREATE_NO_WINDOW|sp.CREATE_NEW_PROCESS_GROUP,close_fds=True)
    Path(name+'.pid').write_text(str(p.pid))
    time.sleep(2)
    if p.poll() is not None:raise RuntimeError(name+' ended, see '+name+'.stderr')
    print(name,'pid',p.pid,flush=True)
def available():
    data=ctypes.create_string_buffer(64)
    ctypes.c_uint32.from_buffer(data).value=64
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(data):raise RuntimeError('RAM probe')
    return int.from_bytes(data.raw[16:24],'little')//1048576
def main():
    mode=sys.argv[1]
    if mode not in ('docker','native','proxy'):raise ValueError('unexpected mode')
    with socket.socket() as s:s.bind(('127.0.0.1',18089))
    if mode=='proxy':
        background([sys.executable,'-I','-B','-u','local_proxy.py'],'proxy')
        return
    print('available RAM MiB',available())
    if available()<1100:raise RuntimeError('need more working RAM')
    verify(W/'model'/MODEL,'57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf')
    verify(W/'model'/PROJECTOR,'6c956be1be0cedf25f0c0452c0ec3d084608a5207ffca064f28ced88ace4d84d')
    r='/weights/' if mode=='docker' else str(W/'model')+'/'
    args=['--threads-http','2','--host','127.0.0.1','--port','8080' if mode=='docker' else '18089',
          '-m',r+MODEL,'--mmproj',r+PROJECTOR,'--alias','qwen35-local','--offline','--no-webui','--no-slots',
          '--no-warmup','--cache-ram','0','--no-cache-prompt','--reasoning','off','--no-mmproj-offload','--image-max-tokens','256',
          '-ngl','0','-np','1','-c','4096','-b','256','-ub','128','-t','3','-tb','3']
    if mode=='docker':
        image='ghcr.io/ggml-org/llama.cpp:server'
        digest=sp.check_output(docker()+['image','inspect',image,'--format','{{index .RepoDigests 0}}'],env=env(),text=True).strip()
        if not digest.startswith('ghcr.io/ggml-org/llama.cpp@sha256:'):raise ValueError('unexpected image')
        Path('docker.digest').write_text(digest)
        argv=docker()+['run','--pull=never','--name',NAME,'--network','none','--read-only','--cap-drop','ALL',
        '--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','96','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=16m',
        '--memory','1420m','--memory-swap','1420m','--cpus','3','--mount','type=bind,src='+str(W/'model')+',dst=/weights,readonly','-d',digest]+args
        sp.run(argv,env=env(),check=True)
        time.sleep(3)
        if sp.check_output(docker()+['inspect',NAME,'--format','{{.State.Running}}'],env=env(),text=True).strip()!='true':raise RuntimeError('container failed to stay up')
        background([sys.executable,'-I','-B','-u','local_proxy.py'],'proxy')
    else:
        verify(W/'native.zip','8ef46ae03336652efd4066b942d3ceae539f1eafda8c587bbe2179be04cb2489')
        exe=next((W/'native').rglob('llama-server.exe'))
        background([str(exe)]+args,'llama')
if __name__=='__main__':main()
