import glob
import os
import shutil
import subprocess
import tempfile
from typing import Any

from telegram_modbot.config import EXPLICIT, NUDENET_ONNX_PATH
from telegram_modbot.infrastructure.database import get_group

_DET: Any = None


def detector() -> Any:
    global _DET
    if _DET is None:
        from nudenet import NudeDetector  # type: ignore[import-untyped]  # no stubs

        _DET = NudeDetector(model_path=NUDENET_ONNX_PATH)
    return _DET


# ----------------------- Aniqlash -----------------------
def score_image(path: str, cid: int) -> tuple[float, list[str]]:
    dets = detector().detect(path) or []

    def cl(d: dict[str, Any]) -> str:
        return str(d.get("class") or d.get("label") or "")

    def sc(d: dict[str, Any]) -> float:
        return float(d.get("score", 0.0))

    expl = [d for d in dets if cl(d) in EXPLICIT]
    s = max([sc(d) for d in expl], default=0.0)
    thr = get_group(cid, "threshold")
    labels = sorted({cl(d) for d in expl if sc(d) >= thr})
    return s, labels


def score_video(path: str, frames: int, cid: int) -> tuple[float, list[str]]:
    tmp = tempfile.mkdtemp(prefix="mod_")
    try:
        subprocess.run(  # noqa: S603  # shortcut: fixed argv, no shell
            [  # noqa: S607  # shortcut: ffmpeg is looked up on PATH, as before
                "ffmpeg",
                # ffmpeg ikkilik nomi deploy muhitiga qarab o'zgarishi mumkin
                "-y",
                "-i",
                path,
                "-vf",
                "fps=1",
                "-frames:v",
                str(int(frames)),
                os.path.join(tmp, "f%03d.jpg"),
            ],
            capture_output=True,
            timeout=120,
        )
        best: float = 0.0
        lab: list[str] = []
        for f in sorted(glob.glob(os.path.join(tmp, "*.jpg"))):
            s, lbl = score_image(f, cid)
            if s > best:
                best, lab = s, lbl
        return best, lab
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
