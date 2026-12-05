import hashlib
import re
import shutil
import sys
from pathlib import Path

pointer, cache, destination = map(Path, sys.argv[1:])
match = re.search(r"(?m)^\s*-?\s*md5:\s*([0-9a-f]{32})\s*$", pointer.read_text())
if match is None:
    raise ValueError("Missing dataset content hash")
digest = match[1]
source = cache / "files" / "md5" / digest[:2] / digest[2:]
if hashlib.md5(source.read_bytes()).hexdigest() != digest:
    raise ValueError("Packaged DVC dataset hash mismatch")
destination.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(source, destination)
