"""Package the advisory Lambda separately from the deployed recovery worker."""
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

root = Path(__file__).resolve().parent
src = root.parent.parent / "control-plane"
# No orchestration handlers or live providers in the advisory package.
with ZipFile(root/"advisor.zip", "w") as z:
    for name in ("__init__.py", "ai/*.py", "ai/prompt-template.md", "policy/*.py"):
        for path in sorted(src.glob(name)):
            info = ZipInfo("control_plane/"+str(path.relative_to(src)))
            info.external_attr = 0o100644 << 16
            z.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED)
