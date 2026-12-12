import json, ssl, threading, urllib.request, urllib.error, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).parent
class H(BaseHTTPRequestHandler):
 def log_message(self,*a): pass
 def do_GET(self):
  if self.path in ('/','/index.html'):
   data=(ROOT/'index.html').read_bytes(); self.send_response(200); self.send_header('content-type','text/html; charset=utf-8'); self.send_header('content-length',str(len(data))); self.end_headers(); self.wfile.write(data)
  else: self.send_response(404); self.end_headers()
 def do_HEAD(self):
  if self.path in ('/','/index.html'):
   data=(ROOT/'index.html').read_bytes(); self.send_response(200); self.send_header('content-type','text/html; charset=utf-8'); self.send_header('content-length',str(len(data))); self.end_headers()
  else: self.send_response(404); self.end_headers()
 def do_POST(self):
  if self.path!='/api/chat': self.send_response(404); self.end_headers(); return
  try:
   req=json.loads(self.rfile.read(int(self.headers.get('content-length',0))))
   p,b,k,m,t=req['provider'],req['base'].rstrip('/'),req['key'],req['model'],req['message']; hist=req.get('history') or []
   if p=='anthropic':
    url=b+'/messages'; headers={'content-type':'application/json','x-api-key':k,'anthropic-version':'2023-06-01'}; body={'model':m,'max_tokens':1024,'messages':[{'role':x['role'],'content':x['content']} for x in hist if x.get('content')]+[{'role':'user','content':t}]}
   elif p=='gemini':
    url=b+'/models/'+m+':generateContent?key='+urllib.parse.quote(k); headers={'content-type':'application/json'}; body={'contents':[{'role':'model' if x['role']=='assistant' else 'user','parts':[{'text':x['content']}]} for x in hist if x.get('content')]+[{'role':'user','parts':[{'text':t}]}]}
   else:
    url=b+'/chat/completions'; headers={'content-type':'application/json','authorization':'Bearer '+k}; body={'model':m,'messages':[{'role':x['role'],'content':x['content']} for x in hist if x.get('content')]+[{'role':'user','content':t}]}
   r=urllib.request.Request(url,data=json.dumps(body).encode(),headers=headers,method='POST')
   with urllib.request.urlopen(r,timeout=120) as resp: j=json.loads(resp.read())
   if p=='anthropic': text=j.get('content',[{}])[0].get('text','')
   elif p=='gemini': text=j.get('candidates',[{}])[0].get('content',{}).get('parts',[{}])[0].get('text','')
   else: text=j.get('choices',[{}])[0].get('message',{}).get('content','')
   out=json.dumps({'text':text or json.dumps(j,ensure_ascii=False)},ensure_ascii=False).encode()
  except Exception as e:
   out=json.dumps({'error':str(e)},ensure_ascii=False).encode()
  self.send_response(200); self.send_header('content-type','application/json; charset=utf-8'); self.send_header('content-length',str(len(out))); self.end_headers(); self.wfile.write(out)
if __name__=='__main__':
 http=ThreadingHTTPServer(('0.0.0.0',80),H)
 https=ThreadingHTTPServer(('0.0.0.0',443),H)
 ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain('/etc/letsencrypt/live/ergoumusehao.cv/fullchain.pem','/etc/letsencrypt/live/ergoumusehao.cv/privkey.pem')
 https.socket=ctx.wrap_socket(https.socket,server_side=True)
 threading.Thread(target=http.serve_forever,daemon=True).start(); https.serve_forever()
