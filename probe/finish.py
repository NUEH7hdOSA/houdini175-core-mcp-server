# py finish.py <production> <results folder> <out.json ...>: copies the GLB files and the replies without local paths.
import json, os, re, shutil, sys
code, dest = sys.argv[1:3]
if not os.path.isdir(dest): os.makedirs(dest)
for path in sys.argv[3:]:
    record = json.load(open(path, encoding='utf-8'))
    name = os.path.basename(path)[:-5]
    text = re.sub(r'[A-Za-z]:(?:\\\\|[\\/])[^"\n]*', '<path>', record['full'])
    with open(os.path.join(dest, name + '.reply.json'), 'w', encoding='utf-8') as f: f.write(text)
    try: job = json.loads(record['full'])['job_id']
    except (ValueError, KeyError): continue
    for folder, _, files in os.walk(os.path.join(code, 'runs', job, 'artifacts')):
        for f in files:
            if f.endswith('.glb'): shutil.copy(os.path.join(folder, f), os.path.join(dest, name + '_' + f))
print(sorted((f, os.path.getsize(os.path.join(dest, f))) for f in os.listdir(dest)))
