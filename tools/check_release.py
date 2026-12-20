"""Compare a CLI and SDK preview with the checked release build and exercise the extracted clients."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from driver_preview import DIST, STEM, contents, verify
from package import cli_files, cli_reference, license_files


def check(directory, stem):
    name = stem + ".tar.gz"
    archive = directory / name
    digest = sha256(archive.read_bytes()).hexdigest()
    if (directory / (name + ".sha256")).read_text() != f"{digest}  {name}\n":
        raise ValueError(f"invalid checksum for {name}")
    # Compare downloaded assets with trusted local builds before executing any code.
    for file in (name, name + ".sha256"):
        if (directory / file).read_bytes() != (DIST / file).read_bytes():
            raise ValueError(f"{file} differs from staging")
    print(f"{digest}  {name}", flush=True)
    entries = list(contents(archive, stem))
    files = dict(entries)
    if len(files) != len(entries):
        raise ValueError(f"duplicate entry in {name}")
    for guide in ("README.md", "cli.md", "c/README.md"):
        if guide not in files:
            continue
        for link in re.findall(r"\]\(([^)]+)\)", files[guide].decode()):
            if link.startswith(("https://", "#")):
                if "/RattleSQL/RattleSQL/blob/main/" in link:
                    raise ValueError(f"unversioned link in {guide}: {link}")
            elif str(Path(guide).parent / link.split("#")[0]) not in files:
                raise ValueError(f"missing file in {guide}: {link}")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=DIST)
    directory = parser.parse_args().directory
    tag = cli_reference()
    if tag == "main":
        raise ValueError("expected a checked release build")
    cli = check(directory, f"rattlesql-{tag}-linux-x86_64")
    if cli != {**cli_files(tag), **license_files()}:
        raise ValueError("CLI files differ from the release checkout")
    preview = check(directory, STEM)
    if preview["cli.md"] != cli["README.md"] or preview["rattlesql"] != cli["rattlesql"]:
        raise ValueError("SDK preview has a different CLI or guide")
    with TemporaryDirectory() as tmp:
        verify(directory / (STEM + ".tar.gz"), Path(tmp))


if __name__ == "__main__":
    main()
