"""Render every complete episode and decode to verify timeline length."""
import argparse
from pathlib import Path
import hashlib, time, json
import imageio_ffmpeg as ff
from .paired_film import render, W, H, HZ

def verify(path,expected):
    stream=ff.read_frames(str(path),pix_fmt="rgb24",input_params=["-threads","1"])
    try:
        props=next(stream)
        if tuple(props['size'])!=(W,H) or abs(float(props['fps'])-HZ)>.01:raise ValueError('video format')
        count=sum(1 for _ in stream)
    finally:
        stream.close()
    if count!=expected:raise ValueError('truncated video')
    return count

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--watch',action='store_true')
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    jobs=json.loads((args.root/'manifest.json').read_bytes())['episodes']
    for job in jobs:
        folder=args.root/job["name"]
        limit=time.monotonic()+900
        while not (folder/'result.json').exists() and args.watch and time.monotonic()<limit:
            time.sleep(5)
        if not (folder/'result.json').exists():break
        result=json.loads((folder/'result.json').read_bytes())
        video=args.out/(job['name']+'.mp4')
        meta=video.with_suffix('.json')
        if meta.exists() and video.exists():
            if hashlib.sha256(video.read_bytes()).hexdigest()==json.loads(meta.read_bytes())['sha256']:continue
            raise RuntimeError('existing file mismatch')
        if not video.exists():
            tmp=video.with_name(f"{video.stem}-encode-{time.time_ns()}.mp4")
            render(folder,tmp)
            tmp.rename(video)
        n=result["steps"]+11+33*result["turns"]+7*int(result["injected"])+37
        verify(video,n)
        meta.write_bytes((json.dumps(dict(sha256=hashlib.sha256(video.read_bytes()).hexdigest(),
                fps=HZ,frames=n,sensor_frames=result["steps"]+1,bytes=video.stat().st_size))+"\n").encode())

if __name__=="__main__":main()
