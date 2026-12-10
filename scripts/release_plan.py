"""Decide whether to release and which version (used by release.yml; runnable locally)."""
import argparse, os, re, subprocess

APP = re.compile(r"^(core/|ui/|assets/|main\.py$|requirements\.txt$|BMX_Setup\.iss$)")


def git(*a):
    return subprocess.run(["git", *a], check=True, capture_output=True, text=True).stdout


def ver(s):
    return tuple(int(x) for x in s.split("."))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bump", choices=("auto", "patch", "minor", "major"), default="auto")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    with open("core/version.py", encoding="utf-8") as f:
        cur = ver(re.search(r'APP_VERSION\s*=\s*"([\d.]+)"', f.read())[1])
    tags = [ver(t[1:]) for t in git("tag", "--list", "v*").split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    last = max(tags, default=None)
    base = "v" + ".".join(map(str, last)) if last else None
    rng = f"{base}..HEAD" if base else "HEAD"
    files = git("diff", "--name-only", rng) if base else git("ls-files")
    changed = [f for f in files.splitlines() if APP.search(f)]

    release, new, reason = True, cur, "first release"
    if not changed and not args.force:
        release, reason = False, f"no app files changed since {base}"
    elif last and cur > last:
        reason = "version was bumped manually"
    elif last:
        level = args.bump
        if level == "auto":
            log = git("log", "--format=%s%n%b", rng)
            if re.search(r"^\w+(\([^)]*\))?!:|^BREAKING CHANGE", log, re.M):
                level = "major"
            else:
                level = "minor" if re.search(r"^feat(\([^)]*\))?:", log, re.M) else "patch"
        a, b, c = last
        new = {"major": (a + 1, 0, 0), "minor": (a, b + 1, 0), "patch": (a, b, c + 1)}[level]
        reason = f"{len(changed)} app files changed since {base}, {level} bump"

    version = ".".join(map(str, new))
    out = f"release={str(release).lower()}\nversion={version}\nreason={reason}\n"
    print(out, end="")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(out)


if __name__ == "__main__":
    main()
