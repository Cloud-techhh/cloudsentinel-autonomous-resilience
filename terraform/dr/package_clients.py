"""Build a deterministic Python 3.12 x86_64 Linux client bundle, offline after download."""
import hashlib
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

root=Path(__file__).resolve().parent
files={'control_plane/__init__.py':b'', 'control_plane/recovery/__init__.py':b''}
for line in (root/'client-deps.sha256').read_text().splitlines():
    digest,filename=line.split()
    path=root/'.checks'/filename
    if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        raise ValueError('Unreviewed dependency '+filename)
    if path.suffix=='.whl':
        with ZipFile(path) as wheel:
            for name in wheel.namelist():
                if not name.endswith('/'):
                    files[name]=wheel.read(name)
    else:
        files['rds.pem']=path.read_bytes()
for name in ('dr_client','dr_acceptance','transactions','ledger'):
    files['control_plane/recovery/'+name+'.py']=(root.parents[1]/'control-plane/recovery'/(name+'.py')).read_bytes()
with ZipFile(root/'clients.zip','w') as archive:
    for key,value in sorted(files.items()):
        entry=ZipInfo(key)
        entry.external_attr=0o100644<<16
        archive.writestr(entry,value,compress_type=ZIP_DEFLATED)
