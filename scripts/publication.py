"""Build a local, non-deployable review copy. No Git operations or network calls."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
TREES = {".github","app","contracts","control-plane","dashboard","docs","fis","helm",
         "observability","resilience-hub","runbooks","scripts","terraform","tests"}
FILES = {".dockerignore",".gitignore","Makefile","README.md","docker-compose.yml",
         "kind-local-registry.yaml","requirements-ci.txt","requirements-operations.txt"}
FIXTURES = {
    "reports/eks-baseline-20261224.json", "reports/discovery/benchmark.json",
    "reports/hardening/held-out.json", "reports/hardening/hardened.json",
    "reports/hardening/original.sha256", "reports/audit-v2/fixture-trust.json",
    "reports/audit-v2/fixture-records.json", "reports/telemetry/live.json",
    "reports/telemetry/synthetic-events.json", "reports/telemetry/simulated-events.json",
}
EXT = {".py",".patch",".sh",".js",".css",".html",".yaml",".yml",".json",".md",".tf",".tftpl",".tpl",".sha256"}
NAMES = {"Dockerfile",".terraform.lock.hcl",".gitkeep","requirements.txt","requirements-linux.txt","requirements-test.txt"}


def sources():
    for name in sorted(FILES | FIXTURES):
        yield Path(name)
    for tree in sorted(TREES):
        for parent, dirs, files in (ROOT/tree).walk():
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"__pycache__", "node_modules"}]
            for name in sorted(files):
                path = parent/name
                if path.suffix in EXT or name in NAMES:
                    yield path.relative_to(ROOT)


def build(target):
    if target == ROOT or ROOT in target.parents:
        raise ValueError("use a new directory outside the operator tree")
    target.mkdir(mode=0o700)
    account = re.search(r'ACCOUNT="(\d{12})"', (ROOT/"control-plane/telemetry/discovery.py").read_text())[1]
    aliases = {}
    def mask(m):
        key = m[0]
        prefix = key.split("-")[0]
        if key not in aliases:
            aliases[key] = prefix+"-"+format(len(aliases)+1,"x").zfill(len(key)-len(prefix)-1)
        return aliases[key]
    for rel in sources():
        path = ROOT/rel
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(rel)
        text = path.read_text()
        text = text.replace(account,"000000000000").replace(str(int(account)+1),"000000000001")
        text = re.sub(r"\b(?:sg|vpc|subnet|i)-[a-f0-9]{17}\b|\bdb-[A-Z0-9]{26}\b", mask, text)
        text = re.sub(r"(?<=/id/)[0-9A-F]{32}", "A"*32, text)
        text = re.sub(r"(?<=workers-)[a-f0-9-]{36}", "00000000-0000-4000-8000-000000000000", text)
        if rel.suffix == ".py":
            text = text.rstrip("\n")+"\n" if text else text
        if rel.name == ".gitignore":
            text += "\n!/reports/\n/reports/**\n!/reports/**/\n"+"".join("!/"+s+"\n" for s in sorted(FIXTURES))
        if rel.suffix == ".md":
            text = re.sub(r"!\[[^\]]*\]\([^)]*reports/[^)]*\)", "", text)
            text = re.sub(r"\[([^\]]+)\]\([^)]*reports/[^)]*\)", r"\1", text)
        if rel == Path("README.md"):
            text = text.replace("See the terminal demo, mobile layout and verified rehearsal.", "See the terminal demo.")
            text = text.replace("Review the separately verified local PostgreSQL evidence under **Recovery & DR**.", "The private PostgreSQL drill evidence is omitted from this copy. Its status should be unavailable.")
            text = text.replace("](docs/demo.md), mobile layout and verified rehearsal.", "](docs/demo.md).")
            text = text.replace("# CloudSentinel\n", "# CloudSentinel\n\n> Source review copy with placeholder identifiers. Do not deploy. Private evidence, credentials, state and plans are excluded. The full custody gate requires the protected checkout. Saved telemetry is de-identified.\n")
        dest = target/rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
        dest.chmod(0o755 if path.stat().st_mode & 0o111 else 0o644)
    (target/"control_plane").symlink_to("control-plane",target_is_directory=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
