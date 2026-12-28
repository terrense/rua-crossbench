"""Publish a review of the PAUSED development prefix. No model or simulator."""
import json, csv, shutil
from pathlib import Path
from collections import Counter
from statistics import median

root=Path("runs/libero-full01")
out=Path("docs/diagnosis")
post=Path("runs/postmortem")
read=lambda p: json.loads(p.read_bytes())
notes=[
"字母汤罐入筐｜两组都抓起过正确汤罐。RUA 第三步把筐的外壁当落点，释放目标距筐体原点 224.8 mm，实际开爪横向跟踪偏差约 9 mm。",
"夹在盘子与小碗间的黑碗｜视觉射线命中目标。原抓法出现双指接触，仍无法稳定带起。宽物体中心夹持与碗沿夹持需要分别检验。",
"中层抽屉｜直接策略在距请求点约 142 mm 时就开始闭合。RUA 最后连续等待七次。需要把手接近方向和持续拉动能力。",
"汤罐和番茄酱入筐｜两个策略的旧候选在全局图中一直为空，仍能看原图。RUA 第一次提起的是黄油，随后没有抓稳酱料。",
"奶油奶酪入筐｜RUA 成功提起约 209 mm，随后多次移动。最后只剩两个控制步，来不及开爪。",
"小碗旁的黑碗｜两组多次瞄准正确物体。观测模型已经提示跨度过大或相似空闭，RUA 仍重试。",
"碗放炉上｜部分落点射线没有命中物体。改指向碗后仍未形成稳定提升，需同时检查边缘与高度。",
"奶酪和黄油入筐｜RUA 分别提起过两件目标，图像分割却长期无候选。末次释放只有九步。直接策略反复发出释放。",
"沙拉酱入筐｜首抓指向沙拉酱，两组均未提稳。RUA 又指向了番茄酱，需结合位置变化做身份核对。",
"桌面中央黑碗｜RUA 在十次移动或开爪后才发起第一次抓取，剩余时间不足以闭合。直接策略三次抓碗也未提起。",
"酒瓶放柜顶｜直接策略多次瞄准酒瓶，接近请求点仍未提起。RUA 后段反复平移，需要验证是否取得进展。",
"开炉并放摩卡壶｜需同时满足设备和放置条件。当前六种平行夹爪技能缺少可靠的开关操作。只看抓取率会误判。",
"烧烤酱入筐｜先后指向番茄酱和汤罐。RUA 最后一次才指向烧烤酱，物体高度变化仅约 1 mm。",
"饼干盒上的黑碗｜只有直接策略。三次请求都指向碗，未提起。暂停前还没有配对的 RUA 结果。"]
def dump(path,x):
    path.write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n",encoding="utf8",newline="\n")
def image(path,name):
    dst=out/"frames"/(name+".png")
    shutil.copyfile(path,dst)
    return str(dst.relative_to(out).as_posix())

def build():
    assert (root/"PAUSE").is_file() and read(root/"status.json")["state"]=="paused"
    (out/"frames").mkdir(parents=True,exist_ok=True)
    rows=[]; totals=Counter(); errors=[]; stats=[]; firsts={}
    files=sorted((post/"control").glob("*.json"))
    assert len(files)==27
    for path in files:
        a=read(path)
        case=a["index"]; name=a["policy"]
        d=root/"pairs"/case/name
        done=read(d/"result.json")
        assert not done["success"] and done["steps"]==a["steps"]
        assert firsts.setdefault(case,done["initial"])==done["initial"]
        title,note=notes[int(case)].split("｜")
        turns=[]; hits=0; lifted=0; closed=0; empty=0; bad=0; recalled=0
        for s in a["trace"]:
            n=f"{s['i']:03d}"
            t=read(d/("turn-"+n+".json"))
            log=t["input"]
            mem=log.get("memory",{})
            stage="selection" if name=="rua" else "direct"
            reply=read(sorted(d.glob(n+"-"+stage+"-*.json"))[-1])
            message=json.loads(reply["raw"])
            branches=log.get("comparison",{}).get("branches",[])
            options=[dict(action=b["action"],score=b["score"],effect=b["outcome"]) for b in branches]
            if branches:
                chosen=branches[message["selected"]]
                assert chosen["action"]==t["action"]
                if chosen["score"]<0:
                    totals["negative"]+=1
                    if max(b["score"] for b in branches)>=0: bad+=1
                totals["suspect"]+=bool(mem["suspect"])
                totals["frames_with_records"]+=bool(mem["bank_size"])
            recalled+=bool(mem.get("recalled"))
            grasp=s["skill"]=="grasp"
            right=s.get("hit") in a["targets"]
            lifts=[k for k in a["targets"] if s["pinch"].get(k,0) and s["dz"][k]>40] if grasp else []
            if grasp:
                hits+=right
                closed+="close" in s
                empty+="close" in s and s["opening"]<=5
                lifted+=bool(lifts)
                if "close" in s:
                    errors.append(s["xy_err"])
                    totals["nominal3d_gt15"]+=s["err"]>15
                if case not in ("0002","0011"):
                    totals["transfer"]+=1
                    totals["aim"]+=right
                    totals["other_body"]+=not right and s["hit"] in s["before"]
                    totals["close_on_ray"]+=right and "close" in s
                    totals["pinch_on_ray"]+=bool(right and "close" in s and s["pinch"].get(s["hit"],0))
                    totals["lift_on_ray"]+=bool(right and s["hit"] in lifts)
            v=log["view"]["data"]
            assert v["remaining"]==done["limit"]-s["start"]
            idx=int(case)
            preview=None
            if n=="000":preview=image(d/(n+"-0.png"),case)
            elif (idx==0 and name=="rua") or (idx==4 and s["i"]==5 and name=="rua"):
                preview=image(d/(n+"-0.png"),case+"-"+name+"-"+n)
            turns.append(dict(i=s["i"],step=[s["start"],s["end"]],action=t["action"],gap=[v["opening_mm"],s["opening"]],
                 regions=len(v["regions"]),view=preview,explanation=message.get("reason",""),alternatives=options,
                 prior_suspect=mem.get("suspect"),bank=mem.get("bank_size"),recall=len(mem.get("recalled",[])),
                 ray=s.get("hit"),wanted=right,xy=s.get("xy_err"),close=s.get("close"),opened=s.get("open"),
                 pinch=s["pinch"],lifts=lifts,height={k:s["dz"][k] for k in a["targets"]},aim=s.get("aim")))
        counts=dict(turns=len(turns),calls=a["calls"],steps=a["steps"],grasps=sum(s["skill"]=="grasp" for s in a["trace"]),
                    target_rays=hits,closed=closed,gap_le_5=empty,lifts=lifted,no_regions=sum(not s["regions"] for s in a["trace"]),
                    negative_with_alternative=bad,recalls=recalled)
        totals.update(counts)
        stats.append(dict(case=case,policy=name,success=0,**counts))
        rows.append(dict(id=case,name=name,title=title,note=note,goal=a["instruction"],limits=done["limit"],turns=turns))
    totals.update(dict(median_xy=median(errors),xy_gt15=sum(x>15 for x in errors)))
    assert [totals[k] for k in ("transfer","aim","close_on_ray","pinch_on_ray","lift_on_ray")]==[71,49,46,25,6]
    assert totals['steps']==8700 and totals["turns"]==229
    with (out/"episodes.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(stats[0]),lineterminator="\n");w.writeheader();w.writerows(stats)
    dump(out/"counts.json",dict(totals))
    check=post/"recheck"
    coverage=read(check/"coverage.json"); assert all(s["exact_first"] for s in coverage)
    probes=[]
    for stem in ["0000-rua-2-surface","0001-bare-0-edge","0002-bare-0-same"]:
        v=read(check/(stem+".json"));assert v["exact_first"] and not v["is_agent_score"]
        probes.append(v)
        for k in ("before","after"): image(check/(stem+"-"+k+".png"),stem+"-"+k)
    dump(out/"probes.json",dict(first_views=coverage,interventions=probes))
    page=Path("tools/review.html").read_text(encoding="utf8")
    result=json.dumps(rows,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    (out/"index.html").write_text(page.replace("/*TRACES*/",result),encoding="utf8",newline="\n")
    print(dict(totals))

if __name__=="__main__":build()
