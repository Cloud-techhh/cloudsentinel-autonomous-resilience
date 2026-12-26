import argparse
import shutil
from pathlib import Path


def backup(database: str, destination: str) -> str:
    source = Path(database)
    if not source.is_file():
        raise FileNotFoundError(database)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return str(target)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a local CloudSentinel SQLite backup")
    parser.add_argument("--database", default="data/cloudsentinel.db")
    parser.add_argument("--destination", required=True)
    args = parser.parse_args()
    print(backup(args.database, args.destination))


if __name__ == "__main__":
    main()
