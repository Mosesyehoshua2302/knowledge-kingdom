"""Local bundler for code that runs on arm64 Linux (AgentCore Runtime, and later Lambda).

No Docker. pip downloads wheels for the target platform with `--only-binary=:all:`,
then the source trees are copied next to them. If a dependency has no wheel for
the target, pip fails and so does the synth, which is what we want.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import jsii
from aws_cdk import ILocalBundling

IGNORE = shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "requirements.txt", "README.md", "agentcore.yaml")


def _bundle_main(agent: str) -> str:
    """Entry file at the zip root. AgentCore runs the first entry point."""
    return (
        f"from agents.{agent}.agent import build_app\n"
        "\n"
        "app = build_app()\n"
        "\n"
        'if __name__ == "__main__":\n'
        "    app.run()\n"
    )


@jsii.implements(ILocalBundling)
class LocalBundler:
    """Install `requirements` for the target platform and copy `trees` into the output.

    `trees` maps a destination folder name to a source directory.
    `files` maps a path inside the output to its text; it is written after the trees are copied.
    """

    def __init__(
        self,
        requirements: Path,
        trees: dict[str, Path],
        files: dict[str, str] | None = None,
        platform: str | tuple[str, ...] = ("manylinux2014_aarch64", "manylinux_2_28_aarch64"),
        python_version: str = "3.12",
    ) -> None:
        self.requirements = requirements
        self.trees = trees
        self.files = files or {}
        self.platform = platform
        self.python_version = python_version

    def try_bundle(self, output_dir: str, *args, **kwargs) -> bool:
        out = Path(output_dir)
        platforms = [self.platform] if isinstance(self.platform, str) else list(self.platform)
        subprocess.run(
            [
                sys.executable, "-m", "pip", "install", "--quiet",
                *[arg for p in platforms for arg in ("--platform", p)],
                "--python-version", self.python_version,
                "--implementation", "cp",
                "--only-binary=:all:",
                "-r", str(self.requirements),
                "-t", str(out),
            ],
            check=True,
        )
        for name, source in self.trees.items():
            shutil.copytree(source, out / name, ignore=IGNORE, dirs_exist_ok=True)
        for name, text in self.files.items():
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (out / name).write_text(text)
        return True


def agent_bundler(agents_dir: Path, name: str) -> LocalBundler:
    """Bundle for one agent: its requirements, agents/shared, agents/<name> and a main.py."""
    tree = {"agents/shared": agents_dir / "shared", f"agents/{name}": agents_dir / name}
    files = {"main.py": _bundle_main(name), "agents/__init__.py": ""}
    return LocalBundler(agents_dir / name / "requirements.txt", tree, files)
