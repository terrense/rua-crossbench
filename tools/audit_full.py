"""Read-only paired audit. No simulation, network, API, or policy feedback."""
import argparse, json
from pathlib import Path
from bench.full import read,same,schedule
from bench import contestant as c
from bench.provider import digest,canonical
from tools.live import paired, estimate

def check(test,label):
    if not test:raise ValueError(label)

def audit_one(folder,profile):
    c.rig.configure(profile)
    r=read(folder/'result.json')
    history=[]
    n=0
    review_count=0
    calls=0
    memory_writes=recalls=0
    previous=None
    for j in range(r['turns']):
        trace=read(folder/f'turn-{j:03d}.json')
        sent=trace['input']
        frame=sent['view']
        d=frame['data']
        same(sorted(frame),['data','seq'])
        keys='carried hand_pixels images instruction opening_mm quat_xyzw_1e4 regions remaining xyz_mm'.split()
        if j:keys.append('stroke')
        same(sorted(d),sorted(keys))
        for box in d['regions']:
            same(sorted(box),sorted('id height_px kind split u v width_mm width_px xyz_mm z_hint_mm'.split()))
        if previous:
            same(previous['stroke'],d['stroke'])
            for k,value in previous['after'].items():same(value,d[k])
        same([j,n,r['limit']-n],[frame['seq'],trace['start'],d['remaining']])
        n+=len(trace['controls'])
        same(n,trace['end'])
        check(0<n<=r['limit'] and all(len(x)==7 and max(map(abs,x))<=1.000001 for x in trace['controls']),'bad OSC')
        same(trace['terminal'],r['success'] and j==r['turns']-1)
        images=[(folder/f'{j:03d}-{i}.png').read_bytes() for i in range(3)]
        def answer(stage,payload):
            nonlocal calls
            files=sorted(folder.glob(f'{j:03d}-{stage}-*.json'))
            check(1<=len(files)<=3,'stage count')
            for attempt,path in enumerate(files):
                req=read(path)
                same([req['seq'],req['stage'],req['attempt']],[j,stage,attempt])
                same(req['signature'],digest(c.body(stage,payload,images,bool(attempt))))
                calls+=1
            return req['raw']
        rua=r['policy']=='rua'
        req=c.reason.public(history,frame,rua)
        if rua:
            prop=answer('proposal',req)
            options=c.reason.candidates(prop)
            expected=dict(**req,proposed=c.protocol.parse(prop)['options'],
                          comparison=c.reason.review(history,frame,options))
            same(sent,expected)
            act=options[c.reason.choose(answer('selection',sent),options)]
            review_count+=len(options)
            memory_writes=req['memory']['bank_size']
            recalls+=int(bool(req['memory']['recalled']))
        else:
            same(req,sent)
            act=c.protocol.interpret(answer('direct',sent))
            options=[act]
        same(trace['action'],act)
        history.append(dict(frame=frame,action=act,options=options))
        previous=trace
    same(n,r['steps'])
    if r['stop']=='invalid_model_output':
        # Incomplete turn has no dispatched action. Keep the failure and mark it separately.
        check(not r['success'] and calls<r['calls'],'invalid action charged')
    else:
        same(calls,r['calls'])
        same(r['stop'],'official_success' if r['success'] else 'horizon')
        if not r['success']:same(n,r['limit'])
    return dict(steps=n,decisions=len(history),calls_checked=calls,
        branches=review_count,visible_bank_entries=memory_writes,recalls=recalls)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    root=args.root
    proto=read(root/'protocol.json')
    same(c.verify(),proto['rua'])
    same(digest(canonical(c.sources()).encode()),proto['source_hash'])
    same(digest(canonical(schedule()).encode()),proto['order'])
    for name,h in proto['evaluator'].items():
        same(digest((Path(c.__file__).parent/name).read_bytes().replace(b'\r\n',b'\n')),h)
    for probe in read(root/'isolation.json'):check(all(probe['checks'].values()),'attestation')
    rows=[]
    summary={}
    import os
    base=Path(os.environ['LIBERO_CONFIG_PATH']).resolve().parent/'src/LIBERO/libero/libero'
    inv=read(root/'inventory.json')
    bd={(r['suite'],r['task_index']):r['bddl'] for r in inv['records']}
    for i,case in enumerate(schedule()):
        pair=root/'pairs'/f'{i:04d}'
        if any(not (pair/k/'result.json').exists() for k in ('rua','bare')):break
        item=bd[case['suite'],case['task_index']]
        path=base/item['path']
        same(digest(path.read_bytes().replace(b'\r\n',b'\n')),item['sha256'])
        mount=path.read_text().splitlines()[0].lower().split()[-1].rstrip(')')
        profile={'libero_floor_manipulation':'floor','libero_tabletop_manipulation':'table',
                 'libero_kitchen_tabletop_manipulation':'table','libero_living_room_tabletop_manipulation':'living',
                 'libero_study_tabletop_manipulation':'study'}[mount]
        for k in ('rua','bare'):
            r=read(pair/k/'result.json')
            same({col:r[col] for col in case},case)
            same(r['policy'],k)
            rows.append(dict(**r,key=pair.name))
            counts=audit_one(pair/k,profile)
            metrics=summary.setdefault(k,{})
            for name,v in counts.items():metrics[name]=metrics.get(name,0)+v
            for label,incr in [('successes',int(r['success'])),('invalid',int(r['stop']=='invalid_model_output'))]:
                metrics[label]=metrics.get(label,0)+incr
    pairs=paired(rows)
    report=dict(status='partial' if len(pairs)<6500 else 'complete',matched_pairs=len(pairs),
        primary=proto['rua'],libero=proto['libero'],summary=summary,
        cost_all_off_peak_cny=sum(p['cny'] for p in pairs),estimate_off_peak=estimate(pairs),
        note='Sensor prefix and request reconstruction for dispatched actions only. No physical replay or server attestation.')
    print(canonical(report))
    if args.output:
        args.output.mkdir(parents=True,exist_ok=True)
        for name,record in [('summary',report),('protocol',proto),('pairs',pairs)]:
            (args.output/(name+'.json')).write_bytes((json.dumps(record,indent=2)+'\n').encode())

if __name__=='__main__':main()
