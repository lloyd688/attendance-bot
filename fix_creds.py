import json

with open('creds.json', 'r') as f:
    raw = f.read()

fixed = raw.replace('\n', r'\n')
data = json.loads(fixed)

with open('creds.json', 'w') as f:
    json.dump(data, f)

print("Fixed!")
