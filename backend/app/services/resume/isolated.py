"""Read an uploaded file in a process of its own, with a limit on time and memory.

A file can be made to keep a reader busy for hours. Here that ends the small process, and not the
background service that works for everyone.
"""

import json
import subprocess
import sys
from dataclasses import asdict

from app.core.config import get_settings
from app.services.resume.extract import Extracted, ExtractionError, extract
from app.services.resume.pdf_text import Line

SECONDS = 60
MEMORY = 2 * 1024**3
MAX_ANSWER = 20 * 1024 * 1024


def extract_isolated(data: bytes, content_type: str, seconds: int = SECONDS) -> Extracted:
    try:
        done = subprocess.run(  # noqa: S603 - a fixed command, the file goes to its input
            [sys.executable, "-m", "app.services.resume.isolated", content_type],
            input=data,
            stdout=subprocess.PIPE,
            timeout=seconds,
            check=False,
        )
        answer = json.loads(done.stdout) if len(done.stdout) <= MAX_ANSWER else {}
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError("Reading this file takes too long. Upload a simpler one.") from exc
    except ValueError:
        answer = {}
    if error := answer.get("error"):
        raise ExtractionError(error)
    if "result" not in answer:  # it ran out of memory, for example
        raise ExtractionError("The file could not be read. It may be damaged.")
    result = answer["result"]
    return Extracted(**result | {"lines": [Line(**line) for line in result["lines"]]})


def read_file(data: bytes, content_type: str) -> Extracted:
    if get_settings().tasks_eager:  # in tests, where a process for each file takes too long
        return extract(data, content_type)
    return extract_isolated(data, content_type)


def _limit_memory() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass  # not on every system; the time limit still holds


if __name__ == "__main__":
    _limit_memory()
    try:
        out = {"result": asdict(extract(sys.stdin.buffer.read(), sys.argv[1]))}
    except ExtractionError as error:
        out = {"error": str(error)}
    json.dump(out, sys.stdout)
