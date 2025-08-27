import requests

url = 'http://127.0.0.1:5000/chat'
try:
    r = requests.post(url, json={'message': 'Hello from test', 'model': 'rimu'}, timeout=10)
    print('STATUS:', r.status_code)
    print('BODY:', r.text)
except Exception as e:
    print('EXC:', e)
