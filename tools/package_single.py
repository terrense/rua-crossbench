"""Bundle the four audited trials for local file:// replay. No network or simulator."""
import argparse
import csv
import hashlib
import importlib.metadata as md
import json
import platform
import shutil
from pathlib import Path


def sha(path):
    with path.open("rb") as fd:
        return hashlib.file_digest(fd,"sha256").hexdigest()


def main(root,out,base):
    rows=json.loads((out/"verified.json").read_bytes())
    lift=rows["manifest"].get("suite")=="robosuite"
    fresh=root.name.startswith(("recheck-","release-"))
    label=root.name.split("-")[0] if fresh else ("lift" if lift else "single")
    with (base/(label+"-resources.csv")).open(encoding="utf-8-sig",newline="") as stream:
        resources=list(csv.DictReader(stream))
    if fresh:
        phase="lift" if lift else "object"
        resources=[r for r in resources if r["phase"]==phase]
        if not resources:raise ValueError("no resource samples")
        with (out/"resources.csv").open("w",encoding="utf8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=list(resources[0]),lineterminator="\n")
            writer.writeheader()
            writer.writerows(resources)
    info={"python":platform.python_version(),"packages":{},"files":{},
          "host":json.loads((base/(label+"-host.json")).read_bytes()),
          "server":json.loads((base/"localq/single_cpu.json").read_bytes()),
          "samples":len(resources),"min_available_mib":min(int(x["available_mib"]) for x in resources),
          "max_mib":{k:max(int(x[k]) for x in resources) for k in ("server_mib","eval_mib","vram_device_mib")}}
    for n in ("numpy","Pillow","opencv-python","opencv-python-headless","mujoco","robosuite","torch","onnxruntime","scipy","tokenizers","imageio-ffmpeg","gym"):
        try:info["packages"][n]=md.version(n)
        except md.PackageNotFoundError:pass
    for rel in ("tools/localq/single_cpu.py","bench/paired_local.py","bench/provider.py","tools/paired_film.py","tools/render_local.py","tools/audit_single.py","tools/single_viewer.html"):
        info["files"][rel]=sha(Path(rel))
    if lift:
        info["files"]["bench/lift_local.py"]=sha(Path("bench/lift_local.py"))
    for path in [base/"localq/native/llama-server.exe",base/"localq/launch.py",*sorted((base/"localq/model").glob("*.gguf"))]:
        info["files"][path.relative_to(base).as_posix()]=sha(path)
    (out/"runtime.json").write_bytes((json.dumps(info,indent=2,ensure_ascii=False)+"\n").encode())
    print(info["samples"],info["min_available_mib"],info["max_mib"],info["packages"])
    files=("single_tests.log","single_boundary.log","single_lint.log","cpu-single.log","single-resources.csv","cpu-film.log","localq/single_cpu.stderr")
    if lift:
        files=("lift-resources.csv","lift-probe.log","lift-local.log","lift-film.log","post_tests.log","post_lint.log")
    if fresh:
        files=(root.name+".log",root.name+"-film.log")
    for name in files:
        if (base/name).is_file():
            dest=out/Path(name).name
            dest.write_bytes((base/name).read_bytes().replace(b"\r\n",b"\n"))
    with (out/"steps.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f,lineterminator="\n")
        w.writerow("name step choice gap_before_mm gap_after_mm status phase start_tick end_tick interference_ticks time_ms memory_count".split())
        for r in rows["results"].values():
            folder=root/r["name"]
            inputs=out/"inputs"/r["name"]
            inputs.mkdir(parents=True,exist_ok=True)
            for t in r["details"]:
                for i,d in enumerate(t["images"]):
                    name=f"{t['seq']:02d}-{i}.png"
                    if sha(folder/name)!=d:raise RuntimeError("input changed")
                    shutil.copyfile(folder/name,inputs/name)
                w.writerow([r["name"],t["seq"]+1,t["choice"],t["gap"],t["after"]["opening_mm"],t["execution"]["status"],t["execution"]["stage"],t["start"],t["end"],t["injected_steps"],t["ms"],(t.get("memory") or {}).get("bank_size","")])
    template=Path("tools/single_viewer.html").read_text(encoding="utf8")
    if lift:
        template=template.replace("汤罐入筐","提起方块").replace("LIBERO · OBJECT / 00 &nbsp; · &nbsp; INITIAL 08","ROBOSUITE 1.4 · LIFT / SEED 00").replace("LIBERO 单场景复盘","robosuite 复盘").replace("8 次决策","3 次决策")
    text=json.dumps(rows,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    (out/"index.html").write_bytes(template.replace("__DATA__",text).encode())


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ["root","out","work"]:parser.add_argument(name,type=Path)
    a=parser.parse_args()
    main(a.root,a.out,a.work)
