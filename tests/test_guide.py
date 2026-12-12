"""사용 가이드 화면 점검 (2026-12-06). 그림 파일이 빠지면 빈 칸으로 보인다."""
from pathlib import Path
import re

WEB = Path(__file__).resolve().parents[1] / "web"


def test_guide_tab_is_wired():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'data-view="guide"' in page and 'id="view-guide"' in page
    assert '<script src="guide.js"></script>' in page
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'guide: "view-guide"' in app and "function renderGuide" in app


def test_every_guide_picture_exists():
    text = (WEB / "guide.js").read_text(encoding="utf-8")
    pictures = re.findall(r'src: "([^"]+)"', text)
    assert len(pictures) >= 15
    for picture in pictures:
        assert (WEB / picture).is_file(), picture
