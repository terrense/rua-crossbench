from agent_harness.manipulation import recovery as rec, rig
from pathlib import Path
import os
import json, math, csv
import numpy as np
from PIL import Image
from collections import Counter
p=Path(os.environ["ABLATE_VIEW"]).resolve()
raw=Path(os.environ["ABLATE_RAW"]).resolve()
m=json.loads((p/'verified.json').read_bytes())
r=m['results']
rv=json.loads((p/'replay.json').read_bytes())['results']
def emit(name,rows):
    with (p/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
res=[]
for a in csv.DictReader((p/'memory_eligibility.csv').open(encoding='utf-8-sig')):
 name=a['name']
 rig.configure('floor' if r[name]['task']=='soup' else 'table')
 i=int(a['turn'])-1
 b,c=rv[name]['details'][i-1:i+1]
 def study(t):
    return rec._frame(t['frame'],t['seq'])
 old,new=study(b),study(c)
 xy=nc=oc=width=shift=ok=nk=None
 if b['action']['skill']!='grasp' or c['action']['skill']!='grasp':reason='not_two_grasps'
 else:
    ba,ca=b['action']['args'],c['action']['args']
    xy=math.dist(rec._target(ba)[:2],rec._target(ca)[:2])
    ob,oc=rec._region(old,ba)
    nb,nc=rec._region(new,ca)
    if ob and nb:
        ok,nk=ob['kind'],nb['kind']
        width=abs(ob['width_mm']-nb['width_mm'])
        shift=math.dist(ob['xyz_mm'][:2],nb['xyz_mm'][:2])
    if xy>35:reason='point_shift_gt_35'
    elif not ob or not nb:reason='region_missing'
    elif oc!=1 or nc!=1:reason='ambiguous'
    elif ok!=nk:reason='shape_changed'
    elif width>14:reason='width_change_gt_14'
    elif shift>35:reason='center_shift_gt_35'
    else:reason='eligible'
    assert (reason=='eligible')==rec._local_retry(old,new,b,c['action'])
 assert (reason=='eligible')==(a['local_retry']=='True')
 res.append(dict(**a,first_exclusion=reason,xy_mm=xy,old_count=oc,new_count=nc,old_shape=ok,new_shape=nk,width_delta=width,center_delta=shift))
print(Counter(a['first_exclusion'] for a in res))
print([(a['name'],a['retry'],a['xy_mm'],a['first_exclusion'],a['old_shape'],a['new_shape'],a['old_count'],a['new_count']) for a in res if a['xy_mm'] is not None and a['xy_mm']<=35])
emit('memory_gates.csv',res)
diff=[]
for pair in m['comparisons']:
 if not pair['all_controls_equal']:continue
 n1,n2=pair['full'],pair['other']
 idx=[]
 if r[n1]['rgb_sha256']!=r[n2]['rgb_sha256']:
    arr=[np.memmap(raw/x/'frames.rgb','u1','r').reshape(-1,2,256,256,3) for x in (n1,n2)]
    for i,(f1,f2) in enumerate(zip(*arr,strict=True)):
        if not np.array_equal(f1,f2):idx.append((i,np.any(f1!=f2,axis=-1).sum(),abs(f1.astype('i2')-f2).max()))
 clips=[]
 for a,b in zip(r[n1]['details'],r[n2]['details'],strict=True):
    for j in range(3):
        if a['images'][j]!=b['images'][j]:
            im=[np.array(Image.open(p/f"inputs/{x}/{a['seq']:02d}-{j}.png")).astype('i2') for x in (n1,n2)]
            clips.append((a['seq']+1,j,int(np.any(im[0]!=im[1],axis=-1).sum()),int(abs(im[0]-im[1]).max())))
 diff.append(dict(full=n1,variant=n2,raw_frames_changed=len(idx),peak_changed_pixels=max([a[1] for a in idx]+[0]),peak_channel_delta=max([a[2] for a in idx]+[0]),model_image_diffs_turn_camera_pixels_peak=clips))
emit('pixels.csv',diff)
print('peak channel delta',max(d['peak_channel_delta'] for d in diff))
