from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

src=Path(__file__).resolve().parents[2]/"control-plane"
with ZipFile(Path(__file__).with_name("collector.zip"),"w") as archive:
    for pattern in ["__init__.py","store/*.py","telemetry/*.py"]:
        for path in sorted(src.glob(pattern)):
            if path.name in ("prevention.py","heal_collector.py"):
                continue
            info=ZipInfo("control_plane/"+str(path.relative_to(src)))
            info.external_attr=0o100644<<16
            archive.writestr(info,path.read_bytes(),compress_type=ZIP_DEFLATED)
