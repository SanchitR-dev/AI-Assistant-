import requests

ollama_url = 'http://localhost:11434'
try:
    r = requests.post(f"{ollama_url}/api/generate", json={'model':'rimu','prompt':'Test from checker'}, timeout=5)
    print('STATUS', r.status_code)
    print('TEXT', r.text)
except Exception as e:
    print('EXC', e)
