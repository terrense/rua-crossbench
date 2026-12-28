"""Build a four-episode decision viewer from an archived run. Does not generate actions."""
import argparse,base64,json,statistics
from pathlib import Path

NAMES={"clean-rua":"正常 · RUA","clean-bare":"正常 · 直连",
       "diagnostic-rua":"首次抓空 · RUA","diagnostic-bare":"首次抓空 · 直连"}

def read(path):
    return json.loads(path.read_text(encoding="utf8"))

def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf8").splitlines()]

def viewer(dst,portable=False):
    root=dst/"evidence"
    protocol=read(root/"protocol.json")
    title=Path(__file__).with_name("pair_viewer.html").read_text(encoding="utf8")
    def source(path):
        if not path.is_file():raise FileNotFoundError(path)
        if not portable:return path.relative_to(dst).as_posix()
        mime="image/png" if path.suffix==".png" else "image/jpeg"
        return f"data:{mime};base64,"+base64.b64encode(path.read_bytes()).decode("ascii")
    episodes=[]
    stats={}
    for name,label in NAMES.items():
        folder=root/name
        result=read(folder/"result.json")
        controls=lines(folder/"osc.jsonl")
        muted=[s for s in controls if s["requested"]!=s["applied"]]
        rows=lines(folder/"decisions.jsonl")
        times=[row["api_ms"] for row in rows]
        stats[name]=dict(steps=result["steps"],decisions=len(rows),success=result["success"],
                         grasps=sum(d["action"]["skill"]=="grasp" for d in rows),
                         api_ms=sum(times),api_median_ms=statistics.median(times),
                         blocked=len(muted),tokens=sum(d["usage"]["total_tokens"] for d in rows))
        if (folder/"requests.jsonl").exists():
            calls=lines(folder/"requests.jsonl")
            stats[name].update(api_calls=len(calls),branches=sum(len(d.get("proposed",[])) for d in rows),
                         recalls=sum(d.get("deliberation",{}).get("recalled",0) for d in rows),
                         positives=len(read(folder/"bank.json")["entries"]) if (folder/"bank.json").exists() else 0)
        items=[]
        for d in rows:
            i=d["seq"]
            pictures=[source(folder/"input"/f"{i:02d}-{k}.png") for k in range(2)]
            pictures.extend(source(folder/"after"/f"{i:02d}-after-{k}.jpg") for k in ("frames","wrist"))
            extra=folder/"input"/f"{i:02d}-2.png"
            if extra.exists():pictures.append(source(extra))
            path=folder/"input"/f"{i:02d}-selection.json"
            items.append(dict(d=d,pics=pictures,selection=read(path) if path.exists() else None,input=read(folder/"input"/f"{i:02d}.json"),
                              blocked=sum(s["seq"]==i for s in muted)))
        note=(f'本回合在第 {muted[0]["n"]}–{muted[-1]["n"]} 步抑制首次抓取闭合。'
              if muted else "本回合没有注入故障。")
        if (root/"continuation.json").exists() and name=="diagnostic-rua":
            note+=" 第227步因输出格式不合法中断，重建相同前缀后续跑。"
        episodes.append(dict(items=items,title=label,result=result,note=note))
    bundle=json.dumps(dict(episodes=episodes,settings=protocol["settings"],system=protocol.get("system") or json.dumps(protocol["prompts"],indent=2,ensure_ascii=False)),
                      ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
    if not portable:
        (dst/"metrics.json").write_text(json.dumps(stats,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        print(json.dumps(stats))
    return title.replace("__PAIR_DATA__",bundle)

def document(dst):
    count=sum(len(lines(dst/"evidence"/k/"decisions.jsonl")) for k in NAMES)
    rows=[f"# {count} 次真实视觉决策","","[实验日志](README.md) · [交互页](steps.html) · [请求审计](audit.json)","",
          "点击主图、腕图可以查看完整输入。开度、执行后主视图和分数用于事后复盘。模型仅在下次决策时取得新的传感器读数。引号内为原始回复的公开理由，可能包含误判。", ""]
    for name,label in NAMES.items():
        folder=dst/"evidence"/name
        rows += ["## "+label, "", f"[视频]({name}.mp4) · [模型原始回复](evidence/{name}/decisions.jsonl) · [控制记录](evidence/{name}/osc.jsonl) · [判分](evidence/{name}/result.json)","",
                 "| 决策 / 步数 | 实际输入 | 动作与模型公开依据 | 开度 mm / 结果 | API |",
                 "|---|---|---|---|---:|"]
        for d in lines(folder/"decisions.jsonl"):
            i=d["seq"]
            p=f"evidence/{name}/input/{i:02d}"
            views=f"[主图]({p}-0.png) [腕图]({p}-1.png) [历史]({p}.json)"
            if (dst/f"{p}-2.png").exists():views+=f" [放大]({p}-2.png)"
            if (dst/f"{p}-selection.json").exists():views+=f" [反事实]({p}-selection.json)"
            after=f"evidence/{name}/after/{i:02d}-after-frames.jpg"
            a=d["action"]
            args=", ".join(f"{k}={v}" for k,v in a["args"].items())
            reason=d["reason"].replace("|","&#124;").replace("\n"," ").replace("<","&lt;")
            step=f"{i+1:02d} · {d['start']}–{d['end']}"
            gap=f"{d['before']['opening_mm']} → {d['after']['opening_mm']}"
            rows.append(f"| {step} | {views} | `{a['skill']}({args})`<br>「{reason}」 | {gap} [执行后]({after}) | {d['api_ms']} ms |")
        rows.append("")
    (dst/"decisions.md").write_text("\n".join(rows),encoding="utf8")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("directory",type=Path)
    parser.add_argument("--portable",type=Path)
    args=parser.parse_args()
    document(args.directory)
    (args.directory/"steps.html").write_text(viewer(args.directory),encoding="utf8")
    if args.portable:args.portable.write_text(viewer(args.directory,True),encoding="utf8")
