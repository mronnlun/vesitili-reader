"""Set the version of the next release in a manifest.json and print it.

Reads the existing tags from stdin, one per line. The next version is one patch step after the newest
release, or the version already in the manifest if that is higher.
"""

import re
import sys
from pathlib import Path


def main() -> None:
    manifest = Path(sys.argv[1])
    text = manifest.read_text(encoding="utf-8")
    pattern = r'("version": ")(\d+)\.(\d+)\.(\d+)(")'
    match = re.search(pattern, text)
    if not match:
        sys.exit(f"No version like 1.2.3 in {manifest}")
    version = tuple(int(part) for part in match.group(2, 3, 4))

    released = [
        tuple(int(part) for part in tag.groups())
        for line in sys.stdin
        if (tag := re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", line.strip()))
    ]
    if released:
        major, minor, patch = max(released)
        version = max(version, (major, minor, patch + 1))

    number = ".".join(map(str, version))
    manifest.write_text(re.sub(pattern, rf"\g<1>{number}\g<5>", text), encoding="utf-8")
    print(number)


if __name__ == "__main__":
    main()
