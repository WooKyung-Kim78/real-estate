"""프로젝트 JSON 을 MP4(1080x1920 쇼츠)로 렌더한다.

사용법: python -m realestate.cli.render --project <project.json> [--mode review|publish] [--out out/file.mp4] [--media-dir <업로드 사진 폴더>]
기본은 워터마크가 있는 검토용(review). publish 는 앱과 동일한 검증을 통과해야 하며, 실패하면 렌더하지 않고 종료 코드 2 를 반환한다.
환경 변수: RENDER_PRESET(x264 preset), RENDER_FRAME_CONCURRENCY, RENDER_INTERPOLATOR(bicubic|bilinear), RENDER_ENCODE_THREADS, FFMPEG_BIN
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from ..lib.export_guard import ExportBlockedError, plan_render
from ..lib.media import is_user_media
from ..lib.schema import parse_project
from ..lib.validate import Issue
from ._args import get_arg, use_utf8_streams

USAGE = "사용법: python -m realestate.cli.render --project <project.json> [--mode review|publish] [--out out/file.mp4] [--media-dir <사진 폴더>]"


def _print_issues(label: str, issues: list[Issue]) -> None:
    if not issues:
        return
    print(f"\n{label} ({len(issues)})", file=sys.stderr)
    for i in issues:
        print(f"  - [{i.code}] {i.message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    use_utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)
    file = get_arg(args, "project")
    mode = get_arg(args, "mode") or "review"
    if not file or mode not in ("review", "publish"):
        print(USAGE, file=sys.stderr)
        return 1
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"프로젝트 파일을 읽을 수 없습니다: {e}", file=sys.stderr)
        return 1
    project, errors = parse_project(data)
    if project is None:
        print("프로젝트 JSON 형식 오류:\n" + "\n".join(f"  - {e}" for e in errors), file=sys.stderr)
        return 1
    plan = plan_render(project, mode, datetime.now(UTC))  # type: ignore[arg-type]
    _print_issues("차단 사유", plan.validation.blockingErrors)
    _print_issues("경고", plan.validation.warnings)
    if not plan.allowed:
        print(f"\n렌더를 중단했습니다: {plan.blockedReason}", file=sys.stderr)
        return 2
    suffix = "publish" if plan.effectiveMode == "publish" else "review"
    out = get_arg(args, "out") or str(Path("out") / f"{project.listing.listingId}-{suffix}.mp4")
    # 사용자가 올린 사진(user-media/…)은 --media-dir(해당 사용자의 사진 폴더)에서 읽는다
    media_dir = get_arg(args, "media-dir")
    if not media_dir and any(is_user_media(p.src) for p in project.photos):
        print(
            "이 프로젝트는 업로드한 사진(user-media)을 사용합니다. --media-dir <사진 폴더> 를 지정하세요. (앱의 내보내기 버튼은 자동으로 지정합니다)",
            file=sys.stderr,
        )
        return 1

    from ..render.render_video import render_project

    last = -1
    started = time.perf_counter()

    def on_progress(p: float) -> None:
        nonlocal last
        pct = int(p * 10) * 10
        if pct != last:
            last = pct
            print(f"렌더링 {pct}%", flush=True)

    try:
        render_project(project, mode, out, media_dir=media_dir, log=lambda m: print(f"  · {m}", flush=True), on_progress=on_progress)  # type: ignore[arg-type]
    except ExportBlockedError as e:
        print(e, file=sys.stderr)
        return 2
    print(f"\n완료: {out}" + (f"  (워터마크: {plan.watermark})" if plan.watermark else "  (게시용, 워터마크 없음)"))
    print(f"영상 길이 {plan.storyboard.seconds:.1f}초 · 걸린 시간 {time.perf_counter() - started:.1f}초")
    return 0


if __name__ == "__main__":
    sys.exit(main())
