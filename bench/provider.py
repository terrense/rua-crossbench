"""Trusted vision broker. No simulator imports. No API access from the guest."""
import json,os,base64,sys,urllib.request,urllib.error,time
from hashlib import sha256
from .protocol import interpret,parse

OPTIONS=dict(model="deepseek-flash",temperature=.1,max_tokens=320,
             thinking={"type":"disabled"},response_format={"type":"json_object"})

SYSTEM="""你是机械臂的唯一决策者。根据当前两幅真实 RGB 观测、指令和本体读数自主决定一次动作。可能出现定位不准、遮挡或动作未达到预期，动作发出不等于生效。禁止假设有真值或额外工具。只输出 JSON 对象，字段为 skill、args 和 reason。reason 用一句简短中文指出可见依据和本次意图，不写思维过程。
图1为固定斜视工作区，图2为随手腕移动的近景，朝向不同。u 从左至右，v 从上至下，图1两轴均为0..999。青色圆圈和编号对应 regions 中的无类别 RGB 轮廓；编号每次变化，有漏检、误检和粘连，也可自行读数。轮廓 u,v 为图1中心，宽高以原图256像素计，z_hint_mm 是平面上直立物体中心的粗略高度，不是深度传感器。工作平面 z=0，+x 大致向图下，+y 向图左，+z 竖直向上。opening_mm 是指间开度，约77全开，空夹闭合接近0。历史记录只代表已发送的动作。
合法动作及 args 的全部字段（只用整数）：
grasp {u,v,height,yaw} 在图1指定像素射线与高度 height(0..260 毫米) 的交点自上抓取。先张开、悬停、下降、夹紧、垂直提起。像素和高度应共同指向期望夹持中心。yaw 为绕竖轴的角度 -90..90，0时沿世界y轴夹紧。
release {u,v,height,clearance} 到图1该像素在 height(0..260 毫米) 高度对应的水平位置，在其上方 clearance(30..300 毫米) 张开手指。像素高度与额外净空分开。
move {x,y,z} 世界坐标相对位移，x,y 为 -350..350，z 为 -300..300 毫米，保持夹爪指令。
open {} 或 close {} 只改变夹爪。wait {steps} 保持1..20步。每步50毫秒，剩余步数见 remaining。"""
def canonical(v):
    return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def digest(data):
    return sha256(data).hexdigest()

def token_input():
    key=os.environ.pop("DEEPSEEK_API_KEY",None)
    if not key:
        if os.name!="nt" or not sys.stdin.isatty():raise RuntimeError("API key missing")
        import msvcrt
        print("Hidden key input ready",flush=True)
        buf=[]
        while True:
            c=msvcrt.getwch()
            if c in ("\r","\n"):break
            if c=="\x03":raise KeyboardInterrupt()
            if c=="\x08":buf=buf[:-1]
            elif c.isprintable():buf.append(c)
        key="".join(buf)
    key=key.strip()
    if not (key.startswith("sk-") and key.isascii() and 20<len(key)<128):raise RuntimeError("invalid credential")
    return key

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def query(key,request,images):
    if [digest(i) for i in images]!=request["view"]["data"]["images"]:raise ValueError("wrong images")
    content=[dict(type="text",text=canonical(request))]
    for img in images:
        content.append(dict(type="image_url",image_url=dict(url="data:image/png;base64,"+base64.b64encode(img).decode())))
    body=dict(**OPTIONS,messages=[dict(role="system",content=SYSTEM),dict(role="user",content=content)])
    payload=canonical(body).encode()
    req=urllib.request.Request("https://api.deepseek.com/v1/chat/completions",data=payload,
        headers={"Content-Type":"application/json","Authorization":"Bearer "+key})
    t=time.monotonic()
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=80) as resp:
            result=json.load(resp)
    except urllib.error.HTTPError as e:
        raise RuntimeError("DeepSeek HTTP "+str(e.code)) from None
    elapsed=round((time.monotonic()-t)*1000)
    model=result["model"]
    if not (model==OPTIONS["model"] or ("4.1" in model and "flash" in model.lower())):
        raise RuntimeError("unexpected model "+model)
    raw=result["choices"][0]["message"]["content"]
    if key in raw:raise ValueError("credential in output")
    action=interpret(raw)
    return dict(raw=raw,model=model,action=action,reason=parse(raw).get("reason",""),
                usage=result.get("usage",{}),api_ms=elapsed,request_sha256=digest(payload))
