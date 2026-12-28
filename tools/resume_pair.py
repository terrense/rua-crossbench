"""Continue one interrupted guest on its identical prefix. Do not replace invalid model responses."""
import json,sys,time
from pathlib import Path
from bench import pair,env,protocol,jail,reason,visual_api
from bench.provider import token_input,canonical,digest
from bench.run import write,append,require_same
from bench.pair import validate

def read(p):return json.loads(p.read_text(encoding="utf8"))
def lines(p):return [json.loads(x) for x in p.read_text(encoding="utf8").splitlines()]

class Restore:
    """Transport replay only. The guest must independently request the same payload."""
    def __init__(self,case):
        self.original=case
        self.old=lines(case/"requests.jsonl")
        self.previous=lines(case/"decisions.jsonl")
        self.pos=0
        self.seq=len(self.previous)
        self.extra=0
        require_same(self.seq,5)
        require_same(len(self.old),12)
        require_same(self.old[-1]["stage"],"proposal")
        require_same(self.old[-1]["repair"],True)
        require_same(self.old[-1]["seq"],self.seq)
        require_same(self.previous[-1]["end"],227)

    def get(self,key,stage,payload,images,repair,case):
        if self.pos<len(self.old):
            call=self.old[self.pos]
            self.pos+=1
            require_same([payload["view"]["seq"],stage,repair,digest(visual_api.body(stage,payload,images,repair))],
                         [call["seq"],call["stage"],call["repair"],call["request_sha256"]])
            return {k:v for k,v in call.items() if k!="seq"}
        if not self.extra:
            if stage!="proposal" or not repair or payload["view"]["seq"]!=self.seq:
                raise ValueError("unexpected restore boundary")
            require_same(lines(case/"osc.jsonl"),lines(self.original/"osc.jsonl"))
            require_same(lines(case/"requests.jsonl"),self.old)
            require_same(read(case/"input"/"05.json"), read(self.original/"input"/"05.json"))
            print("PREFIX VERIFIED: all 227 actions, 12 original API requests and current input",flush=True)
        if payload["view"]["seq"]==self.seq and stage=="proposal":
            self.extra+=1
            require_same(digest(visual_api.body(stage,payload,images,repair)),self.old[-1]["request_sha256"])
        return visual_api.query(key,stage,payload,images,repair)

    def decide(self,key,case,client,frame,images,rua,history):
        idx=frame["seq"]
        src=case/"input"/f"{idx:02d}"
        request=reason.public(history,frame,rua)
        for i,img in enumerate(images):Path(f"{src}-{i}.png").write_bytes(img)
        write(src.with_suffix(".json"),request)
        client.send(frame)
        calls=[]
        def transact(stage,payload,options=None):
            op="ask" if stage=="direct" else stage
            require_same(client.recv(timeout=20),dict(op=op,**payload))
            attempts=5 if idx==self.seq and stage=="proposal" else 2
            for attempt in range(attempts):
                repair=attempt>0
                call=self.get(key,stage,payload,images,repair,case)
                append(case/"requests.jsonl",dict(seq=idx,**call))
                calls.append(call)
                try:
                    value=validate(stage,call["raw"],options)
                    break
                except (TypeError,ValueError,KeyError):
                    if attempt+1==attempts:raise
            client.send(dict(raw=call["raw"]))
            return value
        audit={}
        if rua:
            options=transact("proposal",request)
            proposed=protocol.parse(calls[-1]["raw"])["options"]
            compared=reason.review(history,frame,options)
            final=dict(**request,proposed=proposed,comparison=compared)
            write(Path(f"{src}-selection.json"),final)
            selected=transact("selection",final,options)
            act=options[selected]
            audit.update(deliberation=dict(**compared,selected=selected),proposed=proposed,memory=request["memory"])
        else:
            act=transact("direct",request)
            options=[act]
        require_same(client.recv(),dict(op="act",action=act))
        choice=calls[-1]
        why=protocol.parse(choice["raw"]).get("reason","")
        metrics=dict(usage={t:sum(c["usage"][t] for c in calls) for t in
                      ("total_tokens","completion_tokens","prompt_tokens")},
                     api_ms=sum(c["api_ms"] for c in calls),call_count=len(calls),
                     model=choice["model"],raw=choice["raw"],reason=why,
                     request_sha256=[c["request_sha256"] for c in calls])
        return dict(action=act,**metrics,**audit),dict(frame=frame,action=act,options=options)

def main():
    source=Path("runs/flash02")
    target=Path("runs/flash02-cont")
    target.mkdir(exist_ok=False)
    key=token_input()
    cfg=read(source/"protocol.json")
    for k,h in cfg["code"].items():require_same(digest((Path("bench")/k).read_bytes()),h)
    require_same(cfg["prompts"],visual_api.PROMPTS)
    write(target/"isolation.json",jail.probe(target))
    write(target/"protocol.json",cfg)
    restore=Restore(source/"diagnostic-rua")
    standard=pair.decide
    pair.decide=restore.decide
    result=pair.rollout(key,target/"diagnostic-rua","diagnostic-rua")
    pair.decide=standard
    events=target/"diagnostic-rua"/"decisions.jsonl"
    recovered=lines(events)
    for i,old in enumerate(restore.previous):
        recovered[i]["elapsed_ms"]=old["elapsed_ms"]
        require_same(recovered[i],old)
    recovered[restore.seq]["elapsed_ms"]+=sum(c["api_ms"] for c in restore.old if c["seq"]==restore.seq)
    events.write_text("".join(canonical(d)+"\n" for d in recovered),encoding="utf8")
    write(target/"continuation.json",dict(index=restore.seq,at_control=227,original_requests=restore.pos,
        original_error=read(restore.original/"aborted.json"),extra_format_requests=restore.extra,
        original_request_file_sha256=digest((restore.original/"requests.jsonl").read_bytes()),
        elapsed="Prefix timings original. Interrupted decision includes rejected API durations plus resumed processing, excluding restart and downtime.",
        exception="Extra format requests use identical repair prompt. The original attempt was aborted."))
    results=read(source/"summary.json")
    require_same(results[0]["initial"],result["initial"])
    results.append(result)
    write(target/"summary.json",results)
    last=pair.rollout(key,target/"diagnostic-bare","diagnostic-bare")
    require_same(results[0]["initial"],last["initial"])
    results.append(last)
    write(target/"summary.json",results)
if __name__=="__main__":main()
