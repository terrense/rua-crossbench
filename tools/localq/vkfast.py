"""Verified Windows Vulkan launcher. Keep next to launch.py on drive D."""
import os, sys, socket
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import launch as l

def start():
    root=l.W
    with socket.socket() as s: s.bind(("127.0.0.1",18089))
    l.verify(root/'vulkan.zip','f8d3d694fb2a95afaac9b78187067f25798e3c23b6709a84774f7ab8599efc78')
    l.verify(root/'model'/l.MODEL,'57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf')
    l.verify(root/'model'/l.PROJECTOR,'6c956be1be0cedf25f0c0452c0ec3d084608a5207ffca064f28ced88ace4d84d')
    exe=next((root/'vulkan').rglob('llama-server.exe'))
    previous=l.env
    def clean():
        return dict(previous(),PATH=str(exe.parent)+';'+os.environ['SystemRoot']+'\\System32',
                    CUDA_CACHE_DISABLE='1',GGML_VK_VISIBLE_DEVICES='0')
    l.env=clean
    l.background([str(exe),'--host','127.0.0.1','--port','18089','--offline','--no-webui',
        '--no-slots','--no-warmup','--no-cache-prompt','--cache-ram','0',
        '-m',str(root/'model'/l.MODEL),'--mmproj',str(root/'model'/l.PROJECTOR),
        '--alias','qwen35-local','--reasoning','off','--image-max-tokens','128','-fa','off',
        '-ngl','99','-c','3072','-np','1','-b','128','-ub','128','-t','3','-tb','3'],'vkfast')
if __name__=='__main__':start()
