"""Build the exact merged tree and verify it before atomically selecting the release."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid

MERGED = 'eded45c48d550b6867e1ce1314de64c41cbcfae8'
HEAD = 'e575148e7bb8de7a941779ce79fbd0120bb70773'
QUALIFIED = '2930faf4bfa5818fb33bd3369e92f843810ded13'
project = Path(__file__).resolve().parents[2]
repo = project.parent
out = project/'output/merged-pointer-release-20261111'
evidence = Path(__file__).parent
root = Path('/Users/thomasmain/.local/share/footwork')
previous = root/'current'
old_prefix = previous.resolve()
old = json.loads((old_prefix/'footwork-release.json').read_text())
assert old['source_commit'] == QUALIFIED
assert old['qualification']['native_checks_passed'] == 15
old_metadata_hash = hashlib.sha256((old_prefix/'footwork-release.json').read_bytes()).hexdigest()
launcher = Path('/Users/thomasmain/.local/bin/footwork')
launcher_hash = hashlib.sha256(launcher.read_bytes()).hexdigest()
assert launcher_hash == old['launcher_sha256']


def git(*args):
    return subprocess.check_output(['git', *args], cwd=repo)


tree = git('rev-parse', MERGED+'^{tree}').decode().strip()
assert tree == git('rev-parse', HEAD+'^{tree}').decode().strip()
source = out/'source'
source.mkdir()
files = git('ls-tree', '-r', '--name-only', MERGED).decode().splitlines()
selected = [f for f in files if f == 'LICENSE' or f == 'jevdual/pyproject.toml'
            or f.startswith('jevdual/python/') or f in
            ['jevdual/scripts/build_agent_bundle.py', 'jevdual/scripts/build_capability_wheel.py']]
for name in selected:
    path = source/name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(git('show', MERGED+':'+name))
with (out/'build.txt').open('w') as log:
    subprocess.run([str(old_prefix/'bin/python'), str(source/'jevdual/scripts/build_agent_bundle.py'),
                    '--output', str(out/'bundle'), '--profile', 'full', '--cua-wheel',
                    str(Path(old['bundle'])/old['bundle_manifest']['cua'])],
                   stdout=log, stderr=subprocess.STDOUT, check=True)
manifest = json.loads((out/'bundle/MANIFEST.json').read_text())
for role in ('product', 'cua'):
    assert manifest['files'][manifest[role]] == old['bundle_manifest']['files'][old['bundle_manifest'][role]]
bundle = root/'bundles'/MERGED
prefix = root/'releases'/MERGED
assert not bundle.exists() and not prefix.exists()
shutil.copytree(out/'bundle', bundle)
with (out/'install.txt').open('w') as log:
    subprocess.run([str(old_prefix/'bin/python'), '-I', str(bundle/'install.py'), '--venv', str(prefix),
                    '--python', str(old_prefix/'bin/python'), '--offline', '--profile', 'full'],
                   stdout=log, stderr=subprocess.STDOUT, check=True)
snapshot_code = ('import importlib.metadata as m,json,sys,platform;'
                 'print(json.dumps(dict(python=sys.version,machine=platform.machine(),'
                 'dependencies={d.metadata["Name"].lower():d.version for d in m.distributions()})))')
snapshots = [json.loads(subprocess.check_output([str(p/'bin/python'), '-I', '-c', snapshot_code], text=True))
             for p in (old_prefix, prefix)]
assert snapshots[0] == snapshots[1], 'dependency/interpreter drift; retain inactive release'
(evidence/'runtime-equivalence.json').write_text(json.dumps({
    'merged_commit': MERGED, 'merged_tree': tree, 'pr_head': HEAD, 'pr_head_tree_equal': True,
    'native_qualified_commit': QUALIFIED, 'product_and_cua_wheels_identical': True,
    'python_and_dependency_versions_identical': True, 'runtime': snapshots[1],
    'native_reexecuted_after_merge': False, 'native_result_carried_forward': '15/15 immediate-start fixture'
}, indent=2)+'\n')
host = root/'qualification/macos-coordination-20261111/host'
report = out/'inactive-verification.json'
with (out/'inactive-verification.txt').open('w') as log:
    subprocess.run([str(prefix/'bin/python'), '-I', str(evidence/'verify_release.py'),
                    '--bundle', str(bundle), '--prefix', str(prefix), '--host', str(host),
                    '--report', str(report)], cwd=host, stdout=log, stderr=subprocess.STDOUT, check=True)
verified = json.loads(report.read_text())
assert verified['passed']
shutil.copy2(report, evidence/report.name)
qualification = prefix/'qualification'
qualification.mkdir()
shutil.copytree(old_prefix/'qualification', qualification/'native-qualified')
metadata = {'schema_version': 1, 'source_repository': 'https://github.com/Tom-R-Main/Footwork',
            'source_commit': MERGED, 'source_tree': tree, 'source_merged': True,
            'pull_request': 'https://github.com/Tom-R-Main/Footwork/pull/23', 'qualified_pr_head': HEAD,
            'installed_at': datetime.now(timezone.utc).isoformat(), 'profile': 'full',
            'bundle': str(bundle), 'bundle_manifest': manifest, 'installed_files': verified['wheel_checks'],
            'previous_release': str(old_prefix), 'launcher': str(launcher),
            'launcher_sha256': launcher_hash, 'current': str(previous), 'evidence': str(evidence),
            'qualification_directory': str(qualification),
            'qualification': {**old['qualification'], 'native_immediate_start': 'carried_forward_identical_runtime',
                              'native_execution_source_commit': QUALIFIED,
                              'native_execution_evidence_commit': old['qualification_evidence_commit'],
                              'merged_runtime_and_dependency_versions_identical': True,
                              'native_reexecuted_after_merge': False}}
(prefix/'footwork-release.json').write_text(json.dumps(metadata, indent=2)+'\n')
assert previous.resolve() == old_prefix
assert hashlib.sha256((old_prefix/'footwork-release.json').read_bytes()).hexdigest() == old_metadata_hash
assert hashlib.sha256(launcher.read_bytes()).hexdigest() == launcher_hash
temporary = root/('current-next-'+uuid.uuid4().hex)
os.symlink(prefix, temporary)
os.replace(temporary, previous)
activation = {'merged_source': MERGED, 'source_tree': tree, 'active_release': str(previous.resolve()),
              'previous_release': str(old_prefix), 'launcher_unchanged': True,
              'offline_install': True, 'runtime_equivalence': 'passed',
              'native_result': '15/15 carried forward by identical wheels/dependency versions; no new native input'}
(evidence/'activation.json').write_text(json.dumps(activation, indent=2)+'\n')
print(json.dumps(activation, indent=2))
