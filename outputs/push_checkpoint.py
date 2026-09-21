import os, subprocess, json, re, ast
from pathlib import Path
D = Path(__file__).resolve().parents[1]
G = r'C:\Program Files\Git\cmd\git.exe'
report = []
env = os.environ.copy()
env.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never', GIT_PAGER='cat')
def run(*args):
    p = subprocess.run([G, '-C', str(D), *args], capture_output=True, text=True, errors='replace', env=env, timeout=60)
    report.append({'args': args, 'code': p.returncode, 'output': p.stdout + p.stderr})
    save()
    if p.returncode: raise RuntimeError('Git command failed; see report')
    return p.stdout.strip()
def save():
    (D/'outputs/push_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
try:
    run('status','--short')
    remote = run('remote','get-url','origin')
    assert remote == 'https://github.com/ishaan-bauglir/construction-monitoring.git', 'Unexpected remote'
    run('diff','--','config/captures.json','scripts/progress_counts.py')
    files = ['.gitignore','config/captures.json','scripts/pipeline.py','scripts/progress_counts.py','ui/app.js','ui/index.html','ui/style.css','tools/app_server.py']
    for name in files:
        p = D/name
        text = p.read_text(encoding='utf-8-sig')
        assert p.stat().st_size < 5_000_000, 'Oversized file: '+name
        assert not re.search(r'github_pat_[A-Za-z0-9_]{20,}|ghp_[A-Za-z0-9]{20,}', text), 'Credential detected: '+name
        if name.endswith('.py'): ast.parse(text, filename=name)
    run('add','--',*files)
    run('diff','--cached','--stat')
    if run('diff','--cached','--name-only'):
        run('commit','-m','WIP: drag-and-drop analysis UI and batch job integration', '-m','Checkpoint only: end-to-end upload integration and speed tuning remain unfinished. Local inference blocked by Windows Application Control.')
    run('push','origin','main')
    local = run('rev-parse','HEAD')
    remote_head = run('ls-remote','origin','refs/heads/main').split()[0]
    assert local == remote_head, 'Remote HEAD mismatch'
    run('status','--short')
    report.append({'verified_push': local})
except Exception as e:
    report.append({'error': str(e)})
finally:
    save()
