"""Use only pre-existing D: artifacts. No installation or remote endpoint."""
from pathlib import Path
import importlib.util
import socket
import sys

def start():
    root = Path(sys.argv[1]).resolve(strict=True)
    if root.drive.lower() != 'd:' or root.name != 'localq':
        raise ValueError("D local worker required")
    spec = importlib.util.spec_from_file_location('offline_launcher', root/'launch.py')
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    with socket.socket() as s:
        s.bind(('127.0.0.1',18089))
    if worker.available() < 1200:
        raise RuntimeError("low memory")
    worker.verify(root/'native.zip','8ef46ae03336652efd4066b942d3ceae539f1eafda8c587bbe2179be04cb2489')
    worker.verify(root/'model'/worker.MODEL,'57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf')
    worker.verify(root/'model'/worker.PROJECTOR,'6c956be1be0cedf25f0c0452c0ec3d084608a5207ffca064f28ced88ace4d84d')
    exe = next((root/'native').rglob('llama-server.exe'))
    args = [str(exe),'--threads-http','2','--host','127.0.0.1','--port','18089',
            '-m',str(root/'model'/worker.MODEL),'--mmproj',str(root/'model'/worker.PROJECTOR),
            '--alias','qwen35-local','--offline','--no-webui','--no-slots','--no-warmup',
            '--no-cache-prompt','--cache-ram','0','--reasoning','off','--no-mmproj-offload',
            '--image-max-tokens','128','-ngl','0','-np','1','-c','3072','-b','128','-ub','128',
            '-t','3','-tb','3']
    (root/'single_cpu.json').write_text(worker.json.dumps(dict(args=args,available_mib=worker.available())))
    worker.background(args,'single_cpu')

if __name__ == '__main__':
    start()
