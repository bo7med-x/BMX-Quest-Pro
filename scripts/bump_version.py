"""python scripts/bump_version.py 2.6.1  -> updates the version in core/version.py and BMX_Setup.iss.

Then: build.bat, and attach installer_out\\BMX_Setup_<version>.exe to a GitHub Release tagged v<version>.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    if len(sys.argv) != 2 or not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
        print("usage: python scripts/bump_version.py MAJOR.MINOR.PATCH")
        return 1
    v = sys.argv[1]
    f = ROOT / "core" / "version.py"
    f.write_text(re.sub(r'APP_VERSION = "[^"]*"', f'APP_VERSION = "{v}"', f.read_text(encoding="utf-8")), encoding="utf-8")
    f = ROOT / "BMX_Setup.iss"
    f.write_text(re.sub(r'(#define MyAppVersion\s+)"[^"]*"', rf'\g<1>"{v}"', f.read_text(encoding="utf-8-sig")), encoding="utf-8-sig")
    print(f"version -> {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
