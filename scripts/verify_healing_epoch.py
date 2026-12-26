"""Offline review. Supply trust and latest checkpoint from independent custody."""
import argparse
import json
from pathlib import Path
from control_plane.audit.epoch import decode, legacy, verify_chain

def main():
    p=argparse.ArgumentParser()
    p.add_argument("legacy",type=Path)
    p.add_argument("--records",type=Path)
    p.add_argument("--trust",type=Path)
    args=p.parse_args()
    print(json.dumps(legacy(args.legacy.read_bytes()),indent=2))
    if args.records or args.trust:
        if not (args.records and args.trust):
            p.error("Both records and external trust are required")
        config=json.loads(args.trust.read_text())
        print(verify_chain(json.loads(args.records.read_text()),config["keys"],
                           config["checkpoint"],decode(config["authority"])))

if __name__=="__main__":
    main()
