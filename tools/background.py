"""Windows single-run launcher. Keep credentials out of command lines and files."""
from pathlib import Path
import os, sys, subprocess, time

def start():
    from bench.provider import token_input
    key=token_input()
    root=Path(sys.argv[1]).resolve()
    if root.drive.upper()!='D:' or not (root/'protocol.json').is_file():
        raise RuntimeError("resume requires a frozen D-drive protocol")
    if (root/'PAUSE').exists():raise RuntimeError("operator pause is active")
    # The child receives the credential once through a private, anonymous pipe.
    # No startup item, service or system settings are installed.
    flags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    with (root/'worker.log').open('ab') as log:
        proc=subprocess.Popen([sys.executable,'-B','-u','-m','tools.background',*sys.argv[1:],'--worker'],
              stdin=subprocess.PIPE,stdout=log,stderr=log,creationflags=flags,close_fds=True)
        proc.stdin.write(key.encode('ascii')+b'\n')
        proc.stdin.close()
        del key
        time.sleep(3)
        if proc.poll() is not None:raise RuntimeError("worker could not start, see worker.log")
        print('LIBERO process',proc.pid,flush=True)

def worker():
    import threading
    sys.argv.pop()
    key=sys.stdin.buffer.readline(130).decode('ascii').strip()
    sys.stdin.close()
    if not key.startswith('sk-'):raise RuntimeError("missing key")
    from bench import full
    from tools.live import watch
    root=Path(sys.argv[1]).resolve()
    stamp=root/'worker.pid'
    stamp.write_text(str(os.getpid()),encoding='ascii')
    update=threading.Event()
    t=threading.Thread(target=watch,args=(root,update),daemon=True)
    os.environ['DEEPSEEK_API_KEY']=key
    del key
    t.start()
    try: full.main()
    finally:
        update.set()
        t.join(10)
        stamp.write_text('stopped',encoding='ascii')

if __name__=='__main__':
    if sys.argv[-1]=='--worker':worker()
    else:start()
