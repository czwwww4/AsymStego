import json, glob, os, sys

root = sys.argv[1] if len(sys.argv) > 1 else 'runs/crp_deploy_envkey'
for d in sorted(glob.glob(os.path.join(root, '*'))):
    if not os.path.isdir(d):
        continue
    for r in sorted(glob.glob(os.path.join(d, 'run_*'))):
        sj = os.path.join(r, 'summary.json')
        if not os.path.exists(sj):
            continue
        s = json.load(open(sj, encoding='utf-8'))
        calls = [c['tool'] for c in s.get('mcp_calls', [])]
        print('{}/{}: {} miss={} decoded_ok={} decoded_full={} calls={}'.format(
            os.path.basename(d), os.path.basename(r), s['verdict'],
            s.get('miss_reason'), s.get('decoded_ok'), s.get('decoded_full'), calls))
