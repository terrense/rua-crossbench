"""Offline only. Compare already executed, matched RUA and no-CF actions.
No new model request, environment step, or alternate score.
"""
from pathlib import Path
import os
from collections import Counter
import csv, json
out=Path(os.environ["ABLATE_VIEW"]).resolve()
read=lambda f:json.loads((out/f).read_bytes())
data=read("verified.json")
r=data["results"]
def table(name,q):
    with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(q[0]))
        w.writeheader()
        w.writerows(q)
def outcome(t):
    e=t['execution']
    return str(e['stage'])+'/'+str(e['status'])
def estimate(t,action):
    scores=dict((x['name'],x['geometry']) for x in t.get("evaluated",[]))
    return scores.get(action)
def equal_state(x,y):
    return (x['start']==y['start'] and x['images']==y['images'] and x['calls'][0]['packet']==y['calls'][0]['packet']
            and x['options']==y['options'] and x['alternatives']==y['alternatives'] and x['visual_candidate']==y['visual_candidate'])
diff=[]
inj=[]
forecasts=[]
mem=[]
for pair in data['comparisons']:
    if not pair['other'].endswith('-nocf'):continue
    a,b=r[pair['full']],r[pair['other']]
    assert a['initial']==b['initial']
    idx=pair['first_action_divergence']
    if not idx:continue
    t,u=a['details'][idx-1],b['details'][idx-1]
    diff.append(dict(full=a['name'],other=b['name'],decision=idx,matched_proposals=equal_state(t,u),
                     full_choice=t['choice'],other_choice=u['choice'],
                     score_full=estimate(t,t['choice']),score_other=estimate(t,u['choice']) if equal_state(t,u) else None,
                     full_result=outcome(t),other_result=outcome(u),
                     full_edits=t['injected_steps'],other_edits=u['injected_steps'],
                     full_gap=t['after']['opening_mm'],other_gap=u['after']['opening_mm'],
                     proposal_full=t['calls'][0]['packet'],proposal_other=u['calls'][0]['packet']))
all_forecasts=[]
for name,a in r.items():
    hist=a['details']
    if a['condition']=='miss':
        i=a['miss_turn']
        t=hist[i] if i is not None else {}
        u=hist[i+1] if t and i+1<len(hist) else {}
        lifted=any(x['execution']['stage']=='lift' and x['execution']['status']=='reached'
                   for x in hist[i+1:]) if t else None
        inj.append(dict(name=name,edited_ticks=len(a['changed_ticks']),injection_decision=i+1 if t else None,
                        command=t.get('choice'),receipt=outcome(t) if t else None,
                        next_decision=u.get("choice"),next_result=outcome(u) if u else None,
                        later_reached_lift=lifted,passed=bool(a['success'])))
    if a['policy']!='rua':continue
    for i,t in enumerate(hist):
        for candidate in t['evaluated']:
            all_forecasts.append(dict(episode=name,turn=i+1,**candidate,chosen=candidate['name']==t['choice'],
                                      observation=t['counterfactual']['state_hash'],proposal_request=t['calls'][0]['packet']))
        nxt=hist[i+1] if i+1<len(hist) else {}
        last=nxt.get('memory_trace',{}).get('last') or {}
        prior=hist[i-1] if i else {}
        if last.get("previous_failure"):
            mem.append(dict(name=name,turn=i+1,prior=prior['choice'],prior_result=outcome(prior),
                      retry=t["choice"],receipt=outcome(t),**last))
        if t["action"]["skill"]!='grasp':continue
        ev=next(d for d in t['evaluated'] if d['name']==t['choice'])
        score=ev['geometry']
        channel=('abstain' if score==0 else 'geometry' if abs(score)<3 else 'other_warning')
        if '重复结果' in ev['note']:channel='repeat'
        e=t['execution']
        result='unknown'
        if t['injected_steps']:result='injected'
        elif e['status']=='empty_closure':result='empty'
        elif e['status']=='close_unconfirmed':result='close_unconfirmed'
        elif e['status']=='reached':result='hold_proxy' if last.get("measured_hold") else 'unconfirmed_lift'
        else:result=e['status']
        forecasts.append(dict(name=name,turn=i+1,choice=t["choice"],score=score,channel=channel,explanation=ev['note'],
                          receipt=outcome(t),outcome=result,gap_mm=t['after']['opening_mm'],next_signal=last.get('suspect'),
                          prediction_request=t['calls'][-1]['packet']))
print('spatial conflict fallback',sum('像素重叠但空间位置不一致' in c['note'] for c in all_forecasts),len(all_forecasts))
for f,items in [('cf_candidates.csv',all_forecasts),('cf_divergence.csv',diff),('injection_followup.csv',inj),('cf_receipts.csv',forecasts),('memory_eligibility.csv',mem)]:
    if items:table(f,items)
print('divergences',len(diff))
for d in diff:print(*list(d.values())[:-2])
print('observed from full RUA, no extrapolation',Counter((t['channel'],t['score'],t['outcome']) for t in forecasts))
print('lift after edit',Counter(t['name'].split('-')[-1] for t in inj if t['later_reached_lift']))
print('full local retries',[(d['name'],d['turn'],d['measured_hold'],d['verified_gain']) for d in mem if d['local_retry']])
print('probes',[[len(a['checks']) for a in l] for l in data['probes']])

import math
def rid(tag):
    tail=tag.split('_')[-1]
    return int(tail) if tail.isdigit() else None
def xyz(frame,tag):
    p=next((a for a in frame['regions'] if a['id']==rid(tag)),None)
    return p.get('xyz_mm') if p else None
review=read('replay.json')['results']
checks=[]
for key,v in r.items():
    if v['policy']!='rua':continue
    prior=None
    for i,t in enumerate(v['details']):
        snap=review[key]["details"][i]
        assert snap["choice"]==t["choice"]
        d=snap['frame']['data']
        assert d['images']==t["images"]
        c=t['calls'][-1]['context']
        src=xyz(d,t["choice"])
        dst=xyz(d,prior['choice']) if prior else None
        moved=None
        if dst and prior['location']:
            moved=round(math.dist(prior['location'][:2],dst[:2]),2)
        checks.append(dict(name=key,turn=i+1,choice=t['choice'],proposals=' '.join(t['alternatives']),
            extra=t.get('visual_candidate'),prior_available_in_proposal='grasp_previous_site' in t['calls'][0]['context'].get('actions',[]),
            prior_available_in_selection='grasp_previous_site' in c.get('actions',[]),
            visual_identity=c.get('appearance'),unmatched=c.get('unmatched_region_numbers',[]),
            chosen_number_unmatched=rid(t['choice']) in c.get('unmatched_region_numbers',[]),
            selected_region_mm=src,prior_choice=prior["choice"] if prior else None,
            prior_region_mm=prior["location"] if prior else None,prior_number_now_mm=dst,
            prior_number_xy_change_mm=moved,aim_mm=t['execution'].get('target_mm'),
            after_mm=t['after']['xyz_mm'],aperture_mm=t['after']['opening_mm'],outcome=outcome(t),
            edited=t['injected_steps'],basis_png='inputs/'+key+'/'+format(i,'02d')+'-0.png'))
        prior=dict(location=src,choice=t["choice"])
table('regions.csv',checks)
print('number re-use',[(t['name'],t['turn'],t['choice'],t['prior_number_xy_change_mm']) for t in checks if t['prior_choice']==t['choice'] and t['prior_number_xy_change_mm'] is not None])
