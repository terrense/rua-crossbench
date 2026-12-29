from pathlib import Path
import os
import json, subprocess, imageio_ffmpeg
base=Path(os.environ["ABLATE_VIEW"]).resolve()
d=base/'videos'
videos=sorted(d.glob('*.mp4'))
assert len(videos)==32
ff=imageio_ffmpeg.get_ffmpeg_exe()
total=raw=0
for video in videos:
    r=json.loads(video.with_suffix('.json').read_bytes())
    z=subprocess.run([ff,'-v','error','-xerror','-threads','1','-i',str(video),'-map','0:v','-progress','pipe:1','-nostats','-f','null','-'],check=True,capture_output=True)
    frames=int([l[6:] for l in z.stdout.splitlines() if l.startswith(b'frame=')][-1])
    assert r['frames']==frames
    raw+=r['sensor_frames']
    total+=frames
    print(video.name,frames,r['sensor_frames'])
print(len(videos),'videos',total,'decoded frames,',raw,'source frame pairs')
