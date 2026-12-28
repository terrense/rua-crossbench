"""A local ingress proxy. The server has no network interface except loopback.
Only a bounded text/data-image OpenAI call or a health/model query is accepted.
"""
import sys, os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from launch import docker,env,NAME
from http.server import BaseHTTPRequestHandler,HTTPServer
import json,subprocess as sp
class Local(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def fail(self,code):
        self.send_response(code)
        self.send_header('Content-Length','0');self.end_headers()
    def do_POST(self):self.request_local(True)
    def do_GET(self):self.request_local(False)
    def request_local(self,post):
        if self.client_address[0]!='127.0.0.1' or self.headers.get('Origin') or self.headers.get('Transfer-Encoding'):
            return self.fail(403)
        if self.path not in (['/v1/chat/completions'] if post else ['/health','/v1/models']):
            return self.fail(404)
        cmd=docker()+['exec','-i',NAME,'/usr/bin/curl','-q','--noproxy','*','--silent','--show-error','--max-time','170','-w','\\n%{http_code}']
        data=b''
        if post:
            try:
                n=int(self.headers['Content-Length'])
                if not 0<n<=8000000:return self.fail(413)
                data=self.rfile.read(n)
                obj=json.loads(data)
                if obj.get('stream') or obj.get('model')!='qwen35-local' or obj.get('tools'):return self.fail(400)
                for m in obj['messages']:
                    v=m['content']
                    if isinstance(v,str):continue
                    for a in v:
                        if a.get('type')=='text' and isinstance(a.get('text'),str):continue
                        if a.get('type')=='image_url' and a['image_url']['url'].startswith(('data:image/png;base64,','data:image/jpeg;base64,')):continue
                        return self.fail(403)
            except Exception:return self.fail(400)
            cmd+=['-H','Content-Type: application/json','--data-binary','@-']
        try:
            reply=sp.run(cmd+['http://127.0.0.1:8080'+self.path],input=data,stdout=sp.PIPE,stderr=sp.DEVNULL,env=env(),timeout=175,check=True,creationflags=sp.CREATE_NO_WINDOW).stdout
            body,status=reply.rsplit(b'\n',1)
            self.send_response(int(status));self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        except Exception:return self.fail(502)
server=HTTPServer(('127.0.0.1',18089),Local)
server.serve_forever()
