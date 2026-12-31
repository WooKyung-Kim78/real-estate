"""확인용: 각 장면의 대표 프레임을 PNG 로 저장한다 (영상 속 화면 가독성 점검).

사용법: python -m realestate.cli.stills --project samples/project-with-compare.json [--mode review] [--outdir out/stills] [--media-dir <사진 폴더>]
영상과 같은 합성 코드로 그리므로 글씨·사진 움직임·워터마크가 렌더 결과와 같다 (장면 시작 후 45프레임 또는 끝에서 2프레임 전).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ..lib.export_guard import plan_render
from ..lib.schema import parse_project
from ..lib.storyboard import FPS
from ._args import get_arg, use_utf8_streams

USAGE = "사용법: python -m realestate.cli.stills --project <project.json> [--mode review|publish] [--outdir out/stills] [--media-dir <사진 폴더>]"


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)
    file = get_arg(args, "project")
    mode = get_arg(args, "mode") or "review"
    if not file or mode not in ("review", "publish"):
        print(USAGE, file=sys.stderr)
        return 1
    out_dir = Path(get_arg(args, "outdir") or "out/stills")
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"프로젝트 파일을 읽을 수 없습니다: {e}", file=sys.stderr)
        return 1
    project, errors = parse_project(data)
    if project is None:
        print("프로젝트 JSON 형식 오류:\n" + "\n".join(f"  - {e}" for e in errors), file=sys.stderr)
        return 1
    # 막힌 게시용 요청도 검토용 워터마크가 붙은 화면으로 미리 볼 수 있다
    plan = plan_render(project, mode)  # type: ignore[arg-type]

    from PIL import Image

    from ..render.fast_render import FrameComposer

    out_dir.mkdir(parents=True, exist_ok=True)
    composer = FrameComposer(project, plan, media_dir=get_arg(args, "media-dir"))
    base = Path(file).stem
    scenes = plan.storyboard.scenes
    for i, s in enumerate(scenes):
        frame = min(s.from_ + min(s.duration - 2, 45), plan.storyboard.totalFrames - 1)
        Image.fromarray(composer.compose(frame)).save(out_dir / f"{base}-{i:02d}-{s.type}.png")
    print(f"{len(scenes)}장 저장: {out_dir} (영상 {plan.storyboard.totalFrames / FPS:.1f}초)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
