"""Pure guest/broker agreement on the sensor-only decision protocol."""
import json
if __package__:
    from . import protocol, recovery
else:
    import protocol, recovery

def encode(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def public(history,frame,rua):
    result=dict(view=frame,history=[{"frame":r["frame"],"action":r["action"]} for r in history[-2:]])
    if rua:result["memory"]=recovery.prepare(history,frame)
    return result

def candidates(raw):
    d=protocol.parse(raw)
    if type(d)!=dict or set(d)!={"options"}:raise ValueError("options required")
    choices=d["options"]
    if not isinstance(choices,list) or not 2<=len(choices)<=3:raise ValueError("need 2 or 3 options")
    result=[protocol.interpret(encode(x)) for x in choices]
    if len(set(map(encode,result)))!=len(result):raise ValueError("duplicate option")
    return result

def review(history,frame,choices):
    return recovery.compare(history,frame,choices)

def choose(raw,choices):
    d=protocol.parse(raw)
    if (type(d)!=dict or set(d)!={"selected","reason"} or type(d["selected"])!=int
            or type(d["reason"])!=str or not 0<=d["selected"]<len(choices)):
        raise ValueError("invalid selection")
    return d["selected"]

def deliberate(payload,history,frame,transact):
    proposal=transact("proposal",payload)
    options=candidates(proposal)
    analysis=review(history,frame,options)
    reply=transact("selection",dict(**payload,proposed=protocol.parse(proposal)["options"],
                                   comparison=analysis))
    return options[choose(reply,options)],options
