"""Local-only image test. Does not drive any robot, read API keys or use benchmark assets."""
import urllib.request as http, json, time, io, base64, sys
from pathlib import Path
from PIL import Image, ImageDraw
root='http://127.0.0.1:18089'
class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self,*_):return None
opener=http.build_opener(http.ProxyHandler({}),NoRedirect)
def get(path,payload=None):
    req=http.Request(root+path,None if payload is None else json.dumps(payload).encode(),
                     headers={"Content-Type":"application/json"})
    with opener.open(req,timeout=110) as stream:return json.load(stream)
print(get('/health'),flush=True)
meta=get('/v1/models')
print('models=',[row['id'] for row in meta['data']],flush=True)
assert 'qwen35-local' in {row['id'] for row in meta['data']}
results=[]
for flip in [False,True]:
    im=Image.new("RGB",(320,224),'#f9f9f9')
    pen=ImageDraw.Draw(im)
    x=235 if flip else 85
    pen.rectangle((x-54,58,x+54,166),fill='#12a321')
    x=320-x
    pen.ellipse((x-54,58,x+54,166),fill='#e80000')
    out=io.BytesIO();im.save(out,format='PNG')
    data_url='data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()
    content=[{'type':'image_url','image_url':{'url':data_url}},{'type':'text','text':'What color is the object on the left? Respond with a JSON object containing exactly one field color, a string in English.'}]
    query=dict(model='qwen35-local',messages=[dict(role='user',content=content)],temperature=0,max_tokens=128,stream=False,chat_template_kwargs={'enable_thinking':False},response_format={'type':'json_object'})
    t=time.monotonic()
    response=get('/v1/chat/completions',query)
    m=response['choices'][0]['message']['content']
    result=dict(test='two_shapes_swapped',flipped=flip,expected='red' if flip else 'green',message=m,elapsed_ms=round(1000*(time.monotonic()-t)),usage=response['usage'])
    print(result,flush=True)
    results.append(result)
    Path('visual_smoke.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
