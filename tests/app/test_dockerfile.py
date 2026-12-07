"""The deployed image contains the same runtime data as a local checkout."""

import json
import shlex
from pathlib import Path, PurePosixPath

from thokdesk.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_dockerfile_copies_runtime_data() -> None:
    settings = Settings.model_construct()
    required = {PurePosixPath(settings.thokdesk_data_dir), PurePosixPath(settings.calibration_dir)}
    copied = set()
    workdir = PurePosixPath("/")
    recipe = (ROOT / "Dockerfile").read_text().replace("\\\n", " ")
    for line in recipe.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2:
            continue
        instruction, arguments = parts
        if instruction.upper() == "WORKDIR":
            workdir /= arguments
        if instruction.upper() != "COPY" or arguments.startswith("--from="):
            continue
        *sources, destination = (
            json.loads(arguments) if arguments.startswith("[") else shlex.split(arguments)
        )
        target = workdir / destination
        for source in sources:
            path = PurePosixPath(source)
            for directory in required:
                if directory.is_relative_to(path):
                    installed = target / directory.relative_to(path)
                    if installed == workdir / directory:
                        copied.add(directory)
    assert required <= copied, f"Missing runtime data directories: {required - copied}"
