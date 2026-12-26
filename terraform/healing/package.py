"""Build only the passive evaluator. No Kubernetes or orchestration clients."""
from pathlib import Path
import sys
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED

root=Path(__file__).resolve().parents[2]/"control-plane"
deps=Path(sys.argv[1])
assert (deps/"_cffi_backend.cpython-312-x86_64-linux-gnu.so").exists()
with ZipFile(Path(__file__).with_name("assessment-v2.zip"),"w") as out:
    for path in sorted(deps.rglob("*")):
        if path.is_file() and path.suffix!=".pyc" and path.relative_to(deps).parts[0]!="bin":
            out.writestr(ZipInfo(path.relative_to(deps).as_posix()),path.read_bytes(),compress_type=ZIP_DEFLATED)
    for file in ("__init__.py","audit/__init__.py","audit/hash_chain.py","audit/epoch.py","audit/journal.py","recovery/__init__.py",
                 "recovery/health.py","recovery/assessment.py","telemetry/__init__.py",
                 "telemetry/logging.py","telemetry/discovery.py","telemetry/dependencies.py",
                 "telemetry/prediction.py"):
        out.writestr(ZipInfo("control_plane/"+file),(root/file).read_bytes(),compress_type=ZIP_DEFLATED)
