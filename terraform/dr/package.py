"""Reuse the pinned recovery Lambda runtime and policy implementation."""
from pathlib import Path
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED

root=Path(__file__).resolve().parent
with ZipFile(root.parent/"recovery/worker.zip") as base, ZipFile(root/"dr.zip","w") as archive:
    for name in base.namelist():
        if name!="workflow.json":
            archive.writestr(ZipInfo(name),base.read(name),compress_type=ZIP_DEFLATED)
    archive.writestr(ZipInfo("control_plane/orchestrator/dr.py"),
        (root.parents[1]/"control-plane/orchestrator/dr.py").read_bytes(),compress_type=ZIP_DEFLATED)

import json
import runpy
prep = root.parent/'drill-prep'
render = runpy.run_path(str(prep/'identities.py'))['render']
# Inactive by default. Arming requires a new reviewed plan with a unique execution and start.
manifest = json.loads((prep/'window.json').read_text())
run, start = manifest['run'], manifest['started']
assert (run=='csdr-unarmed' and start==0) or (run!='csdr-unarmed' and type(start)==int and start>0)
(root/'safety.json').write_text(json.dumps(dict(**manifest,identities=render(run,start)),indent=2))
with ZipFile(root/'watch.zip','w') as archive:
    archive.writestr(ZipInfo('watch.py'),(root.parents[1]/'control-plane/recovery/dr_watchdog.py').read_bytes(),compress_type=ZIP_DEFLATED)
