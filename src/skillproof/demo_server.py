"""Local-only, dependency-free reviewer demo using verified fictional fixtures."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from skillproof.demo import PROFILE, ASSESSMENTS, extract_demo, assess_demo

WEB = Path(__file__).with_name('web')
class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/api/examples':
            data = {'profile': PROFILE, 'assessments': {k: {'skill': v[0], 'evidence': v[1]} for k, v in ASSESSMENTS.items()}}
            return self.send_data(200, json.dumps(data).encode(), 'application/json; charset=utf-8')
        files = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
        if self.path not in files:
            return self.send_data(404, b'Not found', 'text/plain')
        name, kind = files[self.path]
        self.send_data(200, (WEB / name).read_bytes(), kind + '; charset=utf-8')

    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 16384:
                raise ValueError('Invalid request size')
            obj = json.loads(self.rfile.read(length))
            if not isinstance(obj, dict):
                raise ValueError('Expected a JSON object')
            if self.path == '/api/extract':
                result = extract_demo(obj.get('text'))
            elif self.path == '/api/assess':
                result = assess_demo(obj.get('example'), obj.get('skill'), obj.get('evidence'))
            else:
                return self.send_data(404, b'Not found', 'text/plain')
            self.send_data(200, json.dumps(result).encode(), 'application/json; charset=utf-8')
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self.send_data(400, json.dumps({'error': str(exc)}).encode(), 'application/json; charset=utf-8')

    def log_message(self, format, *args):
        pass  # Do not write candidate-like input to access logs.

def main():
    print('Fictional demo: http://127.0.0.1:8765', flush=True)
    ThreadingHTTPServer(('127.0.0.1', 8765), Handler).serve_forever()

if __name__ == '__main__':
    main()
