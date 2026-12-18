import base64
import hashlib
import hmac
import json
import os
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
LINQ_API_BASE = 'https://api.linqapp.com/api/partner/v3'
MS_USERS_URL = 'https://app.merryshipmas.com/api/v1/public/users'
MS_PROJECT_ID = 'wujie-551d70'
WEBHOOK_MAX_AGE_SEC = 300
MAX_SEEN_IDS = 10000

_SEEN_LOCK = threading.Lock()
_SEEN_QUEUE = deque()
_SEEN_SET = set()
_SEEN_SENDERS = set()


def load_env(path):
    env = {}
    if not path.exists():
        return env
    for raw_line in path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1]
        if k:
            env[k] = v
    return env


def get_cfg(name, default=''):
    return os.environ.get(name) or _ENV.get(name, default)


_ENV = load_env(ROOT / '.env')


def log_info(msg):
    print(f'[wujie] {msg}', file=sys.stderr, flush=True)


def mark_seen_id(key):
    if not key:
        return False
    with _SEEN_LOCK:
        if key in _SEEN_SET:
            return True
        if len(_SEEN_QUEUE) >= MAX_SEEN_IDS:
            oldest = _SEEN_QUEUE.popleft()
            _SEEN_SET.discard(oldest)
        _SEEN_QUEUE.append(key)
        _SEEN_SET.add(key)
        return False


def mark_first_sender(sender):
    if not sender:
        return False
    with _SEEN_LOCK:
        if sender in _SEEN_SENDERS:
            return False
        if len(_SEEN_SENDERS) < MAX_SEEN_IDS:
            _SEEN_SENDERS.add(sender)
        return True


def verify_linq_signature(secret, raw_bytes, headers):
    msg_id = (headers.get('webhook-id') or '').strip()
    ts_str = (headers.get('webhook-timestamp') or '').strip()
    sig_header = (headers.get('webhook-signature') or '').strip()
    if not msg_id or not ts_str or not sig_header:
        return False, 'missing Standard Webhooks headers'
    try:
        ts_val = int(ts_str)
    except ValueError:
        return False, 'invalid webhook-timestamp'
    if abs(time.time() - ts_val) > WEBHOOK_MAX_AGE_SEC:
        return False, 'stale webhook-timestamp'

    secret_b64 = secret[6:] if secret.startswith('whsec_') else secret
    try:
        key_bytes = base64.b64decode(secret_b64)
    except Exception:
        return False, 'invalid signing secret encoding'

    signed = f'{msg_id}.{ts_str}.'.encode('utf-8') + raw_bytes
    expected = base64.b64encode(hmac.new(key_bytes, signed, hashlib.sha256).digest()).decode('ascii')
    for part in sig_header.split(' '):
        if part.startswith('v1,') and hmac.compare_digest(expected, part[3:]):
            return True, 'ok'
    return False, 'signature mismatch'


def build_reply_text(inbound_text, is_first):
    cleaned = (inbound_text or '').strip()
    cmd = cleaned.lower().lstrip('/')
    first_word = cmd.split()[0] if cmd else ''

    if cmd in ('help', '?') or first_word == 'help':
        return (
            'Wujie (无界) SMS — multi-AI account aggregator.\n\n'
            'Commands:\n'
            '• about — What Wujie does\n'
            '• link — Open the web app\n'
            '• help — Show this menu\n\n'
            'Chat with your own API keys & auto-failover across 16+ AI providers at https://ergoumusehao.cv'
        )
    if cmd == 'about' or first_word == 'about':
        return (
            'Wujie (无界) brings global AI together with zero barriers. '
            'Add multiple AI provider keys (NVIDIA, OpenRouter, Groq, Gemini, OpenAI, Anthropic & more) — '
            'when one hits a limit, Wujie auto-switches to the next while keeping your full chat context.\n\n'
            'Web app: https://ergoumusehao.cv'
        )
    if cmd == 'link' or first_word == 'link':
        return (
            'Wujie Web App: https://ergoumusehao.cv\n'
            'Connect your own AI API keys and chat with automatic quota failover.'
        )
    if is_first or cmd in ('hi', 'hello', 'hey', 'start', ''):
        return (
            'Welcome to Wujie (无界) SMS! This is the text companion for Wujie — '
            'a multi-AI aggregator with auto-failover across your own API keys.\n\n'
            'Reply "help", "about", or "link", or use full AI chat with your own keys on the web: https://ergoumusehao.cv'
        )
    return (
        'Thanks for texting Wujie (无界) SMS! This line is our SMS companion for Wujie\'s multi-AI aggregator. '
        'For live AI answers using your own API keys (with automatic quota failover and context memory), '
        'chat anytime at https://ergoumusehao.cv\n\n'
        'Reply "help", "about", or "link" for options.'
    )


def report_merry_shipmas(sender):
    ms_key = get_cfg('MS_INGEST_KEY')
    if not ms_key:
        log_info('MS_INGEST_KEY missing; skipping Merry Shipmas report')
        return
    if not sender:
        log_info('sender missing; skipping Merry Shipmas report')
        return
    digest = hmac.new(
        ms_key.encode('utf-8'),
        f'{MS_PROJECT_ID}:linq:{sender}'.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()[:24]
    payload = {
        'project_id': MS_PROJECT_ID,
        'channel': 'linq',
        'hashed_person_id': f'u_{digest}',
    }
    req = urllib.request.Request(
        MS_USERS_URL,
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'X-MS-Ingest-Key': ms_key,
            'User-Agent': 'wujie-linq/1.0',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            log_info(f'merryshipmas report status={resp.status}')
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')[:200]
        log_info(f'merryshipmas report failed status={e.code} body={body}')
    except Exception as e:
        log_info(f'merryshipmas report error={e}')


def send_linq_reply(chat_id, sender, reply_text, message_id):
    api_key = get_cfg('LINQ_API_KEY')
    if not api_key:
        log_info('LINQ_API_KEY missing; cannot send reply')
        return

    idem_key = f'wujie-{message_id}'[:255] if message_id else None
    msg_obj = {'parts': [{'type': 'text', 'value': reply_text}]}
    if idem_key:
        msg_obj['idempotency_key'] = idem_key

    if chat_id:
        url = f'{LINQ_API_BASE}/chats/{urllib.parse.quote(chat_id, safe="")}/messages'
        body = {'message': msg_obj}
    elif sender:
        url = f'{LINQ_API_BASE}/messages'
        body = {'to': [sender], 'message': msg_obj}
    else:
        log_info('neither chat_id nor sender present; skipping Linq reply')
        return

    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
            'User-Agent': 'wujie-linq/1.0',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp_body = resp.read().decode('utf-8', 'replace')[:240]
            log_info(f'linq send ok status={resp.status} chat_id={chat_id} resp={resp_body}')
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8', 'replace')[:300]
        log_info(f'linq send http_error status={e.code} chat_id={chat_id} body={err_body}')
    except Exception as e:
        log_info(f'linq send error={e} chat_id={chat_id}')


def process_inbound_message(chat_id, sender, text, message_id):
    is_first = mark_first_sender(sender or chat_id)
    report_merry_shipmas(sender)
    reply_text = build_reply_text(text, is_first)
    send_linq_reply(chat_id, sender, reply_text, message_id)


def extract_message_received(payload):
    data = payload.get('data') or {}
    chat = data.get('chat') or {}
    chat_id = chat.get('id') or data.get('chat_id') or ''
    msg_obj = data.get('message') or {}
    message_id = data.get('id') or msg_obj.get('id') or payload.get('event_id') or ''
    direction = data.get('direction') or ''
    sender_handle = data.get('sender_handle') or data.get('from_handle') or {}
    is_me = sender_handle.get('is_me')
    if is_me is None:
        is_me = data.get('is_from_me')
    sender = sender_handle.get('handle') or data.get('from') or ''
    parts = data.get('parts') or msg_obj.get('parts') or []
    text_chunks = [
        p.get('value', '')
        for p in parts
        if isinstance(p, dict) and p.get('type') == 'text' and isinstance(p.get('value'), str)
    ]
    text = ' '.join(text_chunks).strip()
    return {
        'chat_id': chat_id,
        'message_id': message_id,
        'direction': direction,
        'is_me': bool(is_me),
        'sender': sender,
        'text': text,
    }


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send_json(self, status, obj):
        out = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('content-type', 'application/json; charset=utf-8')
        self.send_header('content-length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            data = (ROOT / 'index.html').read_bytes()
            self.send_response(200)
            self.send_header('content-type', 'text/html; charset=utf-8')
            self.send_header('content-length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()

    def do_HEAD(self):
        if self.path in ('/', '/index.html'):
            data = (ROOT / 'index.html').read_bytes()
            self.send_response(200)
            self.send_header('content-type', 'text/html; charset=utf-8')
            self.send_header('content-length', str(len(data)))
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == '/linq/webhook':
            self._handle_linq_webhook()
            return
        if path != '/api/chat':
            self.send_response(404)
            self.end_headers()
            return
        try:
            req = json.loads(self.rfile.read(int(self.headers.get('content-length', 0))))
            p, b, k, m, t = req['provider'], req['base'].rstrip('/'), req['key'], req['model'], req['message']
            hist = req.get('history') or []
            if p == 'anthropic':
                url = b + '/messages'
                headers = {'content-type': 'application/json', 'x-api-key': k, 'anthropic-version': '2023-06-01'}
                body = {
                    'model': m,
                    'max_tokens': 1024,
                    'messages': [{'role': x['role'], 'content': x['content']} for x in hist if x.get('content')]
                    + [{'role': 'user', 'content': t}],
                }
            elif p == 'gemini':
                url = b + '/models/' + m + ':generateContent?key=' + urllib.parse.quote(k)
                headers = {'content-type': 'application/json'}
                body = {
                    'contents': [
                        {'role': 'model' if x['role'] == 'assistant' else 'user', 'parts': [{'text': x['content']}]}
                        for x in hist
                        if x.get('content')
                    ]
                    + [{'role': 'user', 'parts': [{'text': t}]}]
                }
            else:
                url = b + '/chat/completions'
                headers = {'content-type': 'application/json', 'authorization': 'Bearer ' + k}
                body = {
                    'model': m,
                    'messages': [{'role': x['role'], 'content': x['content']} for x in hist if x.get('content')]
                    + [{'role': 'user', 'content': t}],
                }
            r = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method='POST')
            with urllib.request.urlopen(r, timeout=120) as resp:
                j = json.loads(resp.read())
            if p == 'anthropic':
                text = j.get('content', [{}])[0].get('text', '')
            elif p == 'gemini':
                text = j.get('candidates', [{}])[0].get('content', {}).get('parts', [{}])[0].get('text', '')
            else:
                text = j.get('choices', [{}])[0].get('message', {}).get('content', '')
            out = json.dumps({'text': text or json.dumps(j, ensure_ascii=False)}, ensure_ascii=False).encode()
        except Exception as e:
            out = json.dumps({'error': str(e)}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('content-type', 'application/json; charset=utf-8')
        self.send_header('content-length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _handle_linq_webhook(self):
        try:
            length = int(self.headers.get('content-length', 0))
        except ValueError:
            self._send_json(400, {'error': 'invalid content-length'})
            return
        raw_bytes = self.rfile.read(max(0, length))

        secret = get_cfg('LINQ_WEBHOOK_SECRET')
        if secret:
            ok, reason = verify_linq_signature(secret, raw_bytes, self.headers)
            if not ok:
                log_info(f'webhook rejected: {reason}')
                self._send_json(401, {'error': reason})
                return
        else:
            log_info('warning: LINQ_WEBHOOK_SECRET not configured; accepting unverified webhook')

        try:
            payload = json.loads(raw_bytes.decode('utf-8'))
        except Exception:
            self._send_json(400, {'error': 'invalid json'})
            return

        event_type = payload.get('event_type')
        event_id = payload.get('event_id') or ''
        if event_type != 'message.received':
            log_info(f'webhook ignored event_type={event_type} event_id={event_id}')
            self._send_json(200, {'ok': True, 'ignored': event_type})
            return

        info = extract_message_received(payload)
        if info['is_me'] or info['direction'] == 'outbound':
            log_info(f'webhook ignored self/outbound msg_id={info["message_id"]}')
            self._send_json(200, {'ok': True, 'ignored': 'outbound'})
            return

        dedup_key = info['message_id'] or event_id
        if mark_seen_id(dedup_key):
            log_info(f'webhook duplicate ignored id={dedup_key}')
            self._send_json(200, {'ok': True, 'duplicate': True})
            return

        log_info(
            f'webhook accepted event_id={event_id} msg_id={info["message_id"]} '
            f'chat_id={info["chat_id"]} text_len={len(info["text"])}'
        )
        self._send_json(200, {'ok': True})
        threading.Thread(
            target=process_inbound_message,
            args=(info['chat_id'], info['sender'], info['text'], info['message_id']),
            daemon=True,
        ).start()


class TimeoutHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def get_request(self):
        conn, addr = self.socket.accept()
        conn.settimeout(30.0)
        return conn, addr


class TimeoutHTTPSServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, server_address, RequestHandlerClass, ssl_context):
        self.ssl_context = ssl_context
        super().__init__(server_address, RequestHandlerClass)

    def get_request(self):
        conn, addr = self.socket.accept()
        conn.settimeout(15.0)
        ssl_conn = self.ssl_context.wrap_socket(
            conn, server_side=True, do_handshake_on_connect=False
        )
        return ssl_conn, addr

    def process_request_thread(self, request, client_address):
        try:
            request.do_handshake()
            request.settimeout(30.0)
        except Exception:
            self.shutdown_request(request)
            return
        super().process_request_thread(request, client_address)


if __name__ == '__main__':
    http = TimeoutHTTPServer(('0.0.0.0', 80), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(
        '/etc/letsencrypt/live/ergoumusehao.cv/fullchain.pem',
        '/etc/letsencrypt/live/ergoumusehao.cv/privkey.pem',
    )
    https = TimeoutHTTPSServer(('0.0.0.0', 443), H, ctx)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    https.serve_forever()
