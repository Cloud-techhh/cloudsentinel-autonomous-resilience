"""Build from Lambda-compatible wheels staged in .build."""
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

root = Path(__file__).resolve().parent
src = root.parent.parent / "control-plane"
deps = root / ".build"
if not list(deps.glob("rpds/*x86_64*.so")):
    raise SystemExit("Stage Linux dependencies first")
packages = {"attr","attrs","jsonschema","jsonschema_specifications","referencing","rpds","typing_extensions.py"}
files = {str(p.relative_to(deps)): p for p in deps.rglob("*") if p.is_file()
         and (p.relative_to(deps).parts[0] in packages or p.relative_to(deps).parts[0].endswith(".dist-info"))
         and "__pycache__" not in p.parts and "bin" not in p.parts}
# Preserve the deployed worker's embedded ASL without including build scratch files.
workflow = deps / "workflow.json"
workflow.write_bytes((src/"orchestrator/workflow.asl.json").read_bytes().replace(
    b"${RecoveryWorkerArn}", b"arn:aws:lambda:ap-south-1:000000000000:function:cloudsentinel-dev-recovery-worker"))
files["workflow.json"] = workflow
for name in ("__init__.py","orchestrator/__init__.py","orchestrator/models.py",
             "orchestrator/recovery.py","orchestrator/providers.py","orchestrator/incident.schema.json",
             "orchestrator/recovery_verifier.py","simulation/simulate.py","simulation/__init__.py",
             "policy/*.py","scoring/*.py"):
    for path in src.glob(name):
        files["control_plane/"+str(path.relative_to(src))] = path
with ZipFile(root/"worker.zip","w") as z:
    for name,path in sorted(files.items()):
        info = ZipInfo(name)
        info.external_attr = 0o100644 << 16
        z.writestr(info,path.read_bytes(),compress_type=ZIP_DEFLATED)
