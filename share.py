"""Build a source-only Follow360 ZIP with an explicit file list."""

from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
FILES = (
    ".gitignore",
    ".gitattributes",
    "README.md",
    "LICENSE",
    "CHANGELOG.md",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".agents/skills/follow360-tracking/SKILL.md",
    ".agents/skills/follow360-tracking/agents/openai.yaml",
    "Setup.command",
    "Follow360.command",
    "Stabilized 049.command",
    "Yellow Hood.command",
    "Share.command",
    "requirements.txt",
    "mcp_start.py",
    "share.py",
    "test_follow360.py",
    "follow360/track049.npz",
)
MODULES = (
    "__init__",
    "__main__",
    "export",
    "faces",
    "hood",
    "mac",
    "projection",
    "recording049",
    "review",
    "server",
    "source",
    "stabilize",
)


def package(target):
    names = [*FILES, *(f"follow360/{m}.py" for m in MODULES)]
    for name in names:
        path = ROOT / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Expected regular project file {name}")
    with ZipFile(target, "x", ZIP_DEFLATED) as archive:
        for name in names:
            archive.write(ROOT / name, "Follow360/" + name)
    with ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise ValueError("Archive failed validation")
    return target


if __name__ == "__main__":
    filename = datetime.now().strftime("Follow360-Mac-%Y%m%d-%H%M%S.zip")
    print("Saved", package(ROOT.parent / filename))
