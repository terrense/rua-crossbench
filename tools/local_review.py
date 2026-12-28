"""Review only loopback development logs. No RPC, no privileged data."""
import json,shutil
from collections import Counter
from pathlib import Path

def read(p):
    return json.loads(p.read_bytes())

def main():
    post=Path("runs/postmortem")
    out=Path("docs/diagnosis")
    lines=["# 本地 Qwen3.5-0.8B · 汤罐开发初态", "",
           "付费队列保持暂停。使用 [本机图文服务](../../tools/localq/README.md)，Windows 原生 llama.cpp CPU、Q4_0 模型与 Q8_0 投影，模型别名 qwen35-local。Docker 下载中断，未使用容器。每次请求仅到回环地址，策略在 WSL 受限客体运行。推理期间仿真暂停。模型只返回动作 ID，没有额外的文字解释。", "",
           "初试在提案时连续两次输出同一个候选，未执行物理动作。加入互异候选格式后从相同初态重试。以下数据只用于诊断。两组都使用双 RGB、相同几何前端和六种技能，RUA 每步发起两次请求，直接策略一次。提前停止不能换算成榜单成绩。", "",
           "第一轮使用主库 6db7730 和评测仓库 6e50452。RUA 的清单记录提交前的父版本，两个进程实际加载的源内容摘要完全相同。第一轮 RUA 筛选非负分的备选，部分步骤只剩一个选项，该选择不能归功于模型。修订版取消了这项最终强制选择，改为提案前检查持物和近期失败，并保留多种操作。", ""]
    runs=[]
    for name in ["tiny-rua","tiny-bare","local-v2"]:
        folder=post/name
        info=read(folder/"manifest.json")
        assert not info["score_eligible"] and info["local_only"]
        assert all(all(x["checks"].values()) for x in read(folder/"isolation.json"))
        files=sorted(folder.glob('turn-*.json'))
        result=read(folder/"result.json") if (folder/"result.json").exists() else None
        assert result or (name=="local-v2" and len(files)==3)
        records=[]
        for i,file in enumerate(files):
            t=read(file)
            reply=read(folder/(f"{i:02d}-"+("direct" if info["policy"]=="bare" else "selection")+"-0.json"))
            one=len(reply["context"].get("eligible",[]))==1
            proposal=None
            if info["policy"]=="rua":
                proposal=read(folder/f"{i:02d}-proposal-0.json")
                p=json.loads(proposal["reply"])
                opts=p["first"]+" / "+p["second"]
            else:opts="—"
            m=t["execution"]
            records.append(dict(seq=i+1,range=[t["start"],t["end"]],options=opts,only_one=one,
                chosen=json.loads(reply["reply"])["first"],status=m["status"],phase=m["stage"],
                opening=m["opening_mm"],action=t["action"],inference_ms=reply["ms"]+(proposal["ms"] if proposal else 0)))
        stats=Counter(x["status"] for x in records)
        steps=records[-1]["range"][-1]
        label={"tiny-rua":"第一轮 RUA","tiny-bare":"第一轮直接策略","local-v2":"修订版 RUA"}[name]
        outcome="开发上限前未触发官方成功" if result and not result["predicate"] else "中途停止，未计分"
        lines.extend(["## "+label, "", f"{len(records)} 次动作，{steps} 个仿真步。{outcome}。达到技能目标 {stats['reached']} 次，受阻 {stats['blocked']} 次，步数不足 {stats['insufficient_budget']} 次，越界 {stats['out_of_bounds']} 次。", "",
                      "| 步 | 控制步 | 两个备选 | 选择 | 执行阶段 | 回执 | 末端开度 mm | 推理秒 |",
                      "|---:|---|---|---|---|---|---:|---:|"])
        for e in records:
            lines.append("| {} | {}–{} | {} | {}{} | {} | {} | {} | {:.1f} |".format(e["seq"],*e["range"],e["options"],e["chosen"],"（筛后唯一）" if e["only_one"] else "",e["phase"],e["status"],e["opening"],e["inference_ms"]/1000))
        lines.append("")
        runs.append(dict(manifest=info,result=result,records=records))
    assert runs[0]["manifest"]["code"]==runs[1]["manifest"]["code"]
    assert runs[0]["result"]["initial"]==runs[1]["result"]["initial"]
    for n in (0,1,2,3):
        shutil.copyfile(post/"local-v2"/f"{n:02d}-0.png",out/"frames"/f"tiny-{n}.png")
    lines.extend(["第三步前有持物迹象。修订版限制可能主动丢掉已夹物的再次抓取，模型提出两个相反的平移方向并选择 x 负向。移动后夹爪开度仍为 62 mm。出现系统盘无可用空间的告警，推理进程已停止。三步没有证明模型认对了目标，更没有完成入筐。", "",
                  "![初始](frames/tiny-0.png) ![首次抓取后](frames/tiny-1.png) ![再次抓取后](frames/tiny-2.png) ![移动后](frames/tiny-3.png)", "",
                  "每帧重新生成区域编号。相同编号未必对应同一物体。reached 只表示达到技能的运动和开度门槛。旧版超预算时一条拒绝消耗一个中性控制步。第一轮有 16 次动作或连续 3 次同一失败动作的开发上限，修订版也会在连续 2 次预算不足时提前结束。",
                  "", "使用当前主库分支在新的 D 盘目录运行单局开发测试，需先启动服务并设置 RUA_HOME 与 PYTHONPATH。运行 `python -B -m bench.local_trial runs/postmortem/new-dev --index 0 --policy rua`。直接策略可另选空目录并用 `--policy bare`。此命令不读取云端密钥。"])
    lines.extend(["", "## 复测后的离线修正", "",
        "首个抓取后夹爪开度 42 mm，抬升 214 mm，腕图像素指标 200，没有达到 240 的持物阈值。第二个抓取位置与初态的番茄酱区域相符，目标汤罐仍在右侧。不能将此段记成目标恢复。",
        "", "[RUA 后续修订 fe062b6](https://github.com/terrense/ros2-multimodal-robot-collab/commit/fe062b6b36704eff1814a508fa85b6cd19ad8d61)将首个回执标为 uncertain。在这次观测上限制再次抓取，仍可开爪、移动、等待或运输，不把冲突信号写为恢复正例。固定前缀验证通过。此版本未重开模型测试。"])
    (out/"local.md").write_text("\n".join(lines)+"\n",encoding="utf8",newline="\n")
    (out/"local.json").write_text(json.dumps(runs,indent=2)+"\n",encoding="utf8",newline="\n")
if __name__=="__main__": main()
