"""Prepare the one pinned Korean font used for headless Chromium PDFs."""

import argparse
from base64 import b64encode
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


FONT_LOCK = Path(__file__).resolve().parents[2] / "config" / "pdf_font.json"
PDF_FONT_ALIAS = "GKJ PDF Noto Sans KR"
PDF_FONT_FAMILY = "Noto Sans KR"
PDF_FONT_WEIGHTS = (400, 700, 800, 900)
FONT_SAMPLE = "한글괜찮똠힣"


def read_verified_font(path: Path, expected_sha: str) -> bytes:
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise RuntimeError(f"한글 PDF 글꼴을 읽을 수 없습니다: {path}") from exc
    if hashlib.sha256(content).hexdigest() != expected_sha:
        raise RuntimeError(f"한글 PDF 글꼴 SHA-256 불일치: {path}. 캐시를 확인하세요.")
    return content


def prepare_pdf_font(path: Path) -> None:
    lock = json.loads(FONT_LOCK.read_text(encoding="utf-8"))
    if path.is_file():
        read_verified_font(path, lock["sha256"])
        print(f"한글 PDF 글꼴 캐시 확인: {lock['version']} / {path.name}")
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".font-download-", dir=path.parent) as tmp:
        downloaded = Path(tmp) / lock["file"]
        subprocess.run(
            [
                "curl", "--fail", "--silent", "--show-error", "--location",
                "--connect-timeout", "10", "--max-time", "40",
                "--retry", "2", "--retry-max-time", "80",
                "--output", str(downloaded), lock["url"],
            ],
            check=True,
        )
        read_verified_font(downloaded, lock["sha256"])
        downloaded.replace(path)
    print(f"한글 PDF 글꼴 다운로드·검증 완료: {lock['version']} / {path.name}")


def pdf_font_face(path: Path) -> str:
    lock = json.loads(FONT_LOCK.read_text(encoding="utf-8"))
    font = b64encode(read_verified_font(path, lock["sha256"])).decode("ascii")
    return (
        f"@font-face {{ font-family: '{PDF_FONT_ALIAS}'; "
        "font-style: normal; font-weight: 100 900; "
        f"src: url(data:font/ttf;base64,{font}) format('truetype'); }}"
    )


def verify_pdf_font(page) -> None:
    """Fail before PDF printing if Chromium paints Hangul with a fallback face."""
    page.evaluate(
        """async ({weights, sample, family}) => {
          for (const weight of weights) {
            const probe = document.createElement('span');
            probe.id = `gkj-pdf-font-probe-${weight}`;
            probe.style.cssText = `position:absolute;top:0;left:0;font-size:16px;font-weight:${weight}`;
            probe.textContent = sample;
            document.body.append(probe);
          }
          await Promise.all(weights.map(weight => document.fonts.load(`${weight} 16px "${family}"`, sample)));
          await document.fonts.ready;
        }""",
        {"weights": PDF_FONT_WEIGHTS, "sample": FONT_SAMPLE, "family": PDF_FONT_ALIAS},
    )
    session = page.context.new_cdp_session(page)
    try:
        session.send("DOM.enable")
        session.send("CSS.enable")
        root = session.send("DOM.getDocument")["root"]["nodeId"]
        for weight in PDF_FONT_WEIGHTS:
            node = session.send(
                "DOM.querySelector", {"nodeId": root, "selector": f"#gkj-pdf-font-probe-{weight}"}
            )["nodeId"]
            used = session.send("CSS.getPlatformFontsForNode", {"nodeId": node})["fonts"]
            visible = [font for font in used if font["glyphCount"] > 0]
            if not visible or any(
                font["familyName"] != PDF_FONT_FAMILY or not font["isCustomFont"]
                for font in visible
            ):
                families = ", ".join(font["familyName"] for font in visible) or "없음"
                raise RuntimeError(f"PDF 한글 글꼴 렌더링 검증 실패 (굵기 {weight}, 실제 사용: {families})")
    finally:
        session.detach()
        page.evaluate(
            "weights => weights.forEach(w => document.getElementById('gkj-pdf-font-probe-' + w)?.remove())",
            PDF_FONT_WEIGHTS,
        )
    print(f"PDF 한글 글꼴 렌더링 검증 완료: {PDF_FONT_FAMILY} / {PDF_FONT_WEIGHTS}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    prepare_pdf_font(parser.parse_args().path)
