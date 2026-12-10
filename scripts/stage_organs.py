"""data/v2/organs3d/ 의 장기 모형을 Streamlit 정적 서빙 경로(static/organs/)로 복사한다.

모형은 용량 때문에 커밋하지 않는다. 내려받는 법은 docs/ATTRIBUTION_3D.md 참고.
이 스크립트는 복사만 한다. 모형의 모양은 건드리지 않는다.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "v2" / "organs3d"
DST = ROOT / "static" / "organs"
NEEDED = ["skin.glb", "brain.glb", "lung.glb", "heart.glb", "liver.glb",
          "kidney.glb", "colon.glb", "bladder.glb"]


def main() -> int:
    missing = [n for n in NEEDED if not (SRC / n).is_file()]
    if missing:
        print(f"{SRC} 에 없는 파일: {', '.join(missing)}")
        print("docs/ATTRIBUTION_3D.md 의 '내려받아 두는 법'을 먼저 따라 하세요.")
        return 1
    DST.mkdir(parents=True, exist_ok=True)
    for n in NEEDED:
        shutil.copy2(SRC / n, DST / n)
        print(f"복사: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
