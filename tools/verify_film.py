"""Decode all paired movies. Compare unobstructed views against input PNGs and every simulator JPG."""
import argparse, json, hashlib
from pathlib import Path
import cv2
import numpy as np
from film import hold_frames
from PIL import Image

def require(ok,label):
    if not ok:raise ValueError(label)

def verify(root,video,preview):
    name=video.stem
    case=root/name
    decisions=[json.loads(s) for s in (case/"decisions.jsonl").read_text(encoding="utf8").splitlines()]
    info=json.loads((case/"result.json").read_text(encoding="utf8"))
    hz=info["hz"]
    movie=cv2.VideoCapture(str(video))
    require(movie.isOpened() and movie.get(cv2.CAP_PROP_FPS)==hz,video.name)
    n=0
    peak=0
    def read():
        nonlocal n
        ok,pic=movie.read()
        require(ok and pic.shape==(810,1440,3),f"{name} bad frame {n}")
        n+=1
        return pic
    def compare(frame,paths):
        nonlocal peak
        for x,p in zip((148,732),paths):
            with Image.open(p) as im:
                reference=np.asarray(im.convert("RGB").resize((560,560),Image.Resampling.LANCZOS))
            error=np.mean(cv2.absdiff(frame[88:648,x:x+560,::-1],reference))
            peak=max(error,peak)
            require(error<5.0,f"{name} camera mismatch {p} at {n} MAE {error}")
    for d in decisions:
        seq=d["seq"]
        first=read()
        compare(first,[case/"input"/f"{seq:02d}-{k}.png" for k in range(2)])
        count,detail,review=hold_frames(case,d,hz)
        for _ in range(count-1):last=read()
        if preview and (seq==1 or (seq==5 and name=="clean-rua")):
            cv2.imwrite(str(preview/f"{name}-{seq}.jpg"),last)
        if detail:
            first=read()
            with Image.open(case/"input"/f"{seq:02d}-2.png") as im:
                from PIL import ImageOps
                ref=np.asarray(ImageOps.contain(im.convert("RGB"),(1380,560),Image.Resampling.LANCZOS))
            h,w=ref.shape[:2]
            x,y=30+(1380-w)//2,88+(560-h)//2
            require(np.mean(cv2.absdiff(first[y:y+h,x:x+w,::-1],ref))<5.0,"detail crop mismatch")
            for _ in range(detail-1):read()
        for k in range(review):
            table=read()
            if k==0 and seq==1 and preview:cv2.imwrite(str(preview/f"{name}-review.jpg"),table)
        for index in range(d["start"]+1,d["end"]+1):
            compare(read(),[case/k/f"{index:05d}.jpg" for k in ("frames","wrist")])
    for _ in range(2*hz):last=read()
    compare(last,[case/k/f"{info['steps']:05d}.jpg" for k in ("frames","wrist")])
    if preview:cv2.imwrite(str(preview/f"{name}-end.jpg"),last)
    require(not movie.read()[0] and int(movie.get(cv2.CAP_PROP_FRAME_COUNT))==n,"frame count mismatch")
    movie.release()
    return dict(frames=n,fps=hz,seconds=n/hz,checked_control_frames=info["steps"],
                checked_input_pairs=len(decisions),max_camera_mae=round(float(peak),4),
                sha256=hashlib.sha256(video.read_bytes()).hexdigest())

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("run",type=Path)
    p.add_argument("movies",type=Path)
    p.add_argument("--preview",type=Path)
    p.add_argument("--continued",type=Path)
    args=p.parse_args()
    if args.preview:args.preview.mkdir(exist_ok=True)
    report={}
    for k in ("clean-rua","clean-bare","diagnostic-rua","diagnostic-bare"):
        src=args.continued if k.startswith("diagnostic") and args.continued else args.run
        report[k]=verify(src,args.movies/(k+".mp4"),args.preview)
        print(k,report[k],flush=True)
    with (args.movies/"video-checks.json").open("x",encoding="utf8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
        f.write("\n")
