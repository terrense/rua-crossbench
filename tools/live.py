"""Read only committed local episode summaries, without importing the agent or simulator."""
from pathlib import Path
import argparse, csv, html, io, json, time, os
from datetime import datetime

SUITES=('libero_object','libero_spatial','libero_goal','libero_10','libero_90')
LABELS=('Object','Spatial','Goal','Long','LIBERO-90')
def read(path):
    return json.loads(path.read_bytes())

def cost(r):
    u=r['usage']
    return (.02*u['prompt_cache_hit_tokens']+u['prompt_cache_miss_tokens']+4*u['completion_tokens'])/1e6

def paired(rows):
    groups={}
    for r in rows:
        k=(r['suite'],r['task_index'],r['init_index'])
        group=groups.setdefault(k,{})
        if r['policy'] in group:raise ValueError('duplicate')
        group[r['policy']]=r
    result=[]
    for (suite,t,i),g in groups.items():
        if set(g)!={'rua','bare'}: continue
        a,b=g['rua'],g['bare']
        if a['initial']!=b['initial'] or a['limit']!=b['limit']:
            raise ValueError('unpaired input')
        result.append(dict(suite=suite,task=t,init=i,rua=int(a['success']),bare=int(b['success']),
                           a_calls=a['calls'],b_calls=b['calls'],limit=a['limit'],
                           cny=cost(a)+cost(b),key=a['key']))
    return result

def estimate(rows):
    # Reweight each of the four suites equally, even while the next block runs.
    groups=[[r for r in rows if r['suite']==name] for name in SUITES]
    if not all(groups[:4]):return None
    four=sum(500*sum(x['cny'] for x in g)/len(g) for g in groups[:4])
    if groups[4]:
        extra=4500*sum(x['cny'] for x in groups[4])/len(groups[4])
    else:
        extra=4500*400*four/(500*(280+220+300+520))
    return four,four+extra

def atomic(path,txt):
    work=path.with_suffix('.new')
    work.write_bytes(txt.encode())
    work.replace(path)

def report(root,rows):
    pairs=paired(rows)
    s=read(root/'status.json')
    cfg=read(root/'protocol.json')
    estimate_all=estimate(pairs)
    def bounds(v):return f'¥{v:,.0f} – {2*v:,.0f}'
    forecast=[bounds(x) for x in estimate_all] if estimate_all else ['收集样本中']*2
    def row(label,g,n):
        def metric(k):
            wins=sum(r[k] for r in g)
            return f'<b>{wins} / {len(g)}</b> · {100*wins/len(g):.1f}%' if g else '—'
        return f'<tr><td>{label}</td><td>{len(g):,} / {n:,}</td><td>{metric("rua")}</td><td>{metric("bare")}</td><td>{sum(r["a_calls"] for r in g)} / {sum(r["b_calls"] for r in g)}</td></tr>'
    four=[p for p in pairs if p['suite']!='libero_90']
    table=row('四套合计',four,2000)+''.join(row(label,[p for p in pairs if p['suite']==name],
                    4500 if name=='libero_90' else 500) for name,label in zip(SUITES,LABELS))
    recent=''
    for p in pairs[-12:][::-1]:
        def item(policy):
            return '<a href="pairs/'+p['key']+'/'+policy+'/result.json">'+('通过' if p[policy] else '未通过')+' ↗</a>'
        recent+=f'<tr><td>{p["suite"]}</td><td>{p["task"]} / {p["init"]}</td><td>{item("rua")}</td><td>{item("bare")}</td><td>¥{p["cny"]:.3f}</td></tr>'
    state=dict(running='运行中',interrupted='中断',paused='暂停',complete='完成').get(s['state'],'待核验')
    last=datetime.fromtimestamp((root/'status.json').stat().st_mtime)
    money=sum(cost(r) for r in rows)
    n=len(pairs)
    n4=len(four)
    wins=sum(p['rua']>p['bare'] for p in four)
    losses=sum(p['bare']>p['rua'] for p in four)
    latest=''
    if pairs:
        path='pairs/'+pairs[-1]['key']+'/rua/'
        latest=f'<div class="pair"><img src="{path}000-0.png" alt="主相机"><img src="{path}000-1.png" alt="腕相机"><p>最近一对的输入<br>{pairs[-1]["suite"]}<br>任务 {pairs[-1]["task"]}　初态 {pairs[-1]["init"]}<br><a href="{path}turn-000.json">首轮公开观测与动作 ↗</a></p></div>'
    body=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="45"><title>RUA · LIBERO 运行记录</title>
<style>
body{{background:#f3f6f9;color:#102239;max-width:1010px;margin:3em auto;padding:0 18px;font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}}
header{{background:#11293f;color:white;padding:28px 32px;border-radius:15px}}small{{color:#76e2c9;font-weight:600;letter-spacing:.1em}}h1{{line-height:1.2;font-size:32px;margin:12px 0}}
section{{background:white;border-radius:12px;margin-top:18px;padding:16px 24px;overflow:auto}}h2{{font-size:17px;margin:6px 0}}
table{{text-align:left;width:100%;white-space:nowrap;border-collapse:collapse}}th,td{{padding:10px 7px;border-bottom:1px solid #e7edf1}}
th,p,footer{{color:#52647a}}a,b{{color:#066b67}}a{{text-decoration:none}}a:hover{{text-decoration:underline}}
.grid,.pair{{display:flex;flex-wrap:wrap;gap:20px;align-items:center}}.grid>div{{flex:1;min-width:180px}}strong{{display:block;font-size:22px}}img{{width:26%;border-radius:8px}}progress{{width:100%;accent-color:#61d6b8;height:12px}}footer{{padding-top:22px}}
</style><header><small>RUA CROSSBENCH　 /　 LIBERO　 ·　 {state}</small><h1>DeepSeek 4.1 Flash　·　双组实测</h1>
{len(rows):,} / 13,000 局　 ·　主库 {cfg['rua'][:7]}　 ·　最近一次队列写入 {last:%m-%d %H:%M:%S}<progress max="13000" value="{len(rows)}"></progress>
</header><section><h2>只统计双方都已完成且首帧一致的配对</h2><table><tr><th>套件</th><th>已配对</th><th>RUA 通过</th><th>直连通过</th><th>请求 RUA / 直连</th></tr>{table}</table>
<p>常用四套中仅 RUA 成功 {wins} 对，仅直连成功 {losses} 对，结果相同 {n4-wins-losses} 对。LIBERO-90 单独报告。部分结果不可作为全量成绩。</p>{latest}</section>
<section><h2>两组 API 费用估算</h2><div class="grid"><div>已完成局按低峰价<strong>¥{money:.3f}</strong></div><div>四套共 4,000 局<strong>{forecast[0]}</strong></div><div>含扩展共 13,000 局<strong>{forecast[1]}</strong></div></div>
<p>最近一次查询余额 ¥{s.get("balance",0):.2f}，供应商可能延迟扣款。按各套已完成配对的实际输入、缓存和输出 token 均值外推。区间两端分别假定全部低峰或全部高峰。扩展集还没样本时按 400 步线性折算。非账户账单，推理耗时另计。<a href="https://api-docs.deepseek.com/zh-cn/quick_start/pricing/">计价依据 ↗</a></p></section>
<section><h2>最近完成的配对</h2><table><tr><th>套件</th><th>任务 / 初态</th><th>RUA</th><th>直连</th><th>估计低峰费用</th></tr>{recent}</table></section>
<footer>本地结果，每 45 秒刷新。队列时间长时间不变时，请核对 <a href="status.json">进程状态</a>。<a href="pairs.csv">配对明细</a>　<a href="protocol.json">冻结配置</a>　<a href="isolation.json">隔离检查</a>。推理期间模拟暂停。同一物体任务 0 初态 0 曾用于开发。</footer></html>"""
    atomic(root/'index.html',body)
    buf=io.StringIO()
    if pairs:
        w=csv.DictWriter(buf,fieldnames=list(pairs[0]))
        w.writeheader()
        w.writerows(pairs)
    atomic(root/'pairs.csv',buf.getvalue())
    print(s['state'],len(rows),n,'completed pairs, peak/off-peak bounds',forecast,flush=True)

def watch(root,stop,once=False):
    entries={}
    before=None
    while True:
        try:
            path=root/'status.json'
            stat=path.stat()
            if stat.st_mtime_ns!=before or stop.is_set():
                s=read(path)
                for i in range(max(0,len(entries)//2-1),min(6500,s['finished']//2+2)):
                    for policy in ('rua','bare'):
                        k=(i,policy)
                        if k in entries:continue
                        fn=root/'pairs'/f'{i:04d}'/policy/'result.json'
                        if fn.exists():entries[k]=dict(**read(fn),key=f'{i:04d}')
                report(root,list(entries.values()))
                before=stat.st_mtime_ns
        except OSError as e:
            if once:raise
            print('report delayed',type(e).__name__,flush=True)
        if once or stop.is_set():break
        stop.wait(10)

def main():
    from threading import Event
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('--watch',action='store_true')
    args=ap.parse_args()
    watch(args.folder,Event(),once=not args.watch)
if __name__=='__main__':main()
