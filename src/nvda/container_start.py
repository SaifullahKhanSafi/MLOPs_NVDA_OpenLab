import os
import sys
from pathlib import Path


def main():
    evidence = Path(os.environ.get("EVIDENCE_PATH", "/evidence")).resolve()
    if os.geteuid() == 0:
        evidence.mkdir(parents=True, exist_ok=True)
        os.chown(evidence, 10001, 10001)
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
