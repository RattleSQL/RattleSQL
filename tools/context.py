"""Find scoped guides and check or compact the repo plan without building Rattle."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PLAN = Path("PLAN.md")
GUIDE = "AGENTS.md"
LIMIT = 240
HEAVY = 16000
LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
DONE = re.compile(r"^- \[x\] M\d+\. ")


def git_paths(*args):
    output = subprocess.check_output(["git", *args, "-z"], cwd=ROOT)
    return {Path(p.decode()) for p in output.split(b"\0") if p}


def guide_chain(path):
    """Root first. Rattle restricts proof inputs and Pages publishes site verbatim."""
    for folder in reversed(path.parents):
        if folder.parts[:1] == ("site",) or {"proofs", "lemmas"}.intersection(folder.parts):
            break
        yield folder / GUIDE


def limits(text):
    lines = text.splitlines()
    if len(lines) > LIMIT:
        yield f"PLAN.md has {len(lines)} lines, maximum {LIMIT}. Move finished work to docs/checks.md."
    for i, line in enumerate(lines, 1):
        if len(line) > 120:
            yield f"PLAN.md:{i} has {len(line)} characters, maximum 120."


def compact(text):
    """Keep completed outcomes. Remove only their attached, explicitly disposable bullet detail."""
    result = []
    section = False
    removing = False
    for line in text.splitlines(keepends=True):
        if line.startswith("#"):
            section = line.rstrip() == "## Milestones"
        if removing and line.strip() and line.startswith(("  - ", "    ")):
            if re.match(r"^\s*- \[ \]", line):
                raise ValueError("Move unfinished tasks out of the completed milestone before compacting.")
            continue
        removing = bool(section and DONE.match(line) and LINK.search(line))
        result.append(line)
    return "".join(result)


def check(files, plan):
    yield from limits(plan)
    if not re.search(r"^## Now\n\s*[^#\s]", plan, re.M):
        yield "PLAN.md needs a nonempty '## Now' with the next action and a check."
    guides = {guide for path in files for guide in guide_chain(path)}
    for path in sorted(guides | {PLAN}):
        if path not in files:
            yield f"Missing {path}. Add the local responsibilities and a focused check."
            continue
        text = plan if path == PLAN else (ROOT / path).read_text(encoding="utf-8")
        if not text.strip():
            yield f"Empty {path}"
        for target in LINK.findall(text):
            if target.startswith(("#", "https://", "http://")):
                continue
            if not (ROOT / path.parent / target.split("#")[0]).exists():
                yield f"{path} links to missing {target}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compact", action="store_true", help="trim completed milestone details in PLAN.md")
    parser.add_argument("paths", nargs="*", type=Path, help="repo-relative files to work on")
    args = parser.parse_args()
    if not (ROOT / PLAN).is_file():
        sys.exit("Missing PLAN.md at the repository root.")
    original = (ROOT / PLAN).read_text(encoding="utf-8")
    try:
        text = compact(original) if args.compact else original
    except ValueError as exc:
        parser.error(str(exc))
    untracked = git_paths("ls-files", "--others", "--exclude-standard")
    files = {p for p in git_paths("ls-files", "--cached") | untracked if (ROOT / p).is_file()}
    errors = list(check(files, text))
    if errors:
        sys.exit("\n".join(errors))
    if text != original:
        (ROOT / PLAN).write_text(text, encoding="utf-8")
        print("Compacted PLAN.md. Review git diff -- PLAN.md.")
    lines = text.splitlines()
    print(f"PLAN.md · {len(lines)}/{LIMIT} lines · longest {max(map(len, lines))}/120 characters")
    words = len((ROOT / "README.md").read_text(encoding="utf-8").split())
    if words > 250:
        print(f"README.md · {words} words. Aim for 250. Move details into docs and keep the strongest example.")
    if len(lines) >= 200:
        print("Approaching the plan budget. Compact completed work and link longer explanations.")
    paths = args.paths or sorted(untracked | git_paths("diff", "--name-only", "HEAD"))
    guides = {Path(GUIDE)}
    for path in paths:
        if path.is_absolute() or ".." in path.parts:
            parser.error("use repo-relative paths")
        guides.update(guide_chain(path / GUIDE if (ROOT / path).is_dir() else path))
    print("Read", ", ".join(map(str, sorted(guides, key=lambda g: (len(g.parts), g)))))
    for guide in sorted(p for p in files if p.name == GUIDE):
        size = (ROOT / guide).stat().st_size
        if size > HEAVY:
            print(f"{guide} · {size // 1000} KB. Every run there reads all of it. Shorten it.")
    if any(p.suffix == ".antt" or (p.parts[:1] == ("wire",) and p.suffix != ".md") for p in paths):
        print("Review affected callers, clause names in tools/mutation.py and proof claims. Run make verify mutation.")
    print(text.split("## Now\n", 1)[1].split("\n## ", 1)[0].strip())


if __name__ == "__main__":
    main()
