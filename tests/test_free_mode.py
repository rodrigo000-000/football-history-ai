from pathlib import Path
from unittest import mock

from app.pipeline import assemble, ffmpeg, music_gen, subtitles
from app.providers import stock, tts


def test_reattach_punctuation():
    words = [subtitles.Word("Este", 0, .2), subtitles.Word("caso", .2, .4), subtitles.Word("décadas", .4, .9)]
    out = tts._reattach_punctuation("Este caso, décadas.", words)
    assert [w.text for w in out] == ["Este", "caso,", "décadas."]


def test_captions_in_ass(tmp_path):
    w = [subtitles.Word("Hola.", 0, .5)]
    subtitles.build_ass(w, [], tmp_path / "a.ass", total_duration=5, captions=[(0, 4, "Londres, 1888")])
    txt = (tmp_path / "a.ass").read_text()
    assert "LONDRES, 1888" in txt and "\\fad(" in txt


def test_music_generation(tmp_path):
    p = music_gen.generate(tmp_path / "m.mp3", 12, seed=3)
    assert abs(ffmpeg.duration(p) - 12) < 0.6
    assert ffmpeg.volume_stats(p)["mean_db"] > -40


def test_grade_normalize(tmp_path):
    src = tmp_path / "s.mp4"
    ffmpeg.run(["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=8", "-pix_fmt", "yuv420p", str(src)])
    out = assemble.normalize_clip(src, tmp_path / "o.mp4", 5.35, "bw")
    info = ffmpeg.probe(out)["streams"][0]
    assert (info["width"], info["height"]) == (1080, 1920)
    assert abs(ffmpeg.duration(out) - 5.35) < 0.1


class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def json(self):
        return self._d


def test_stock_selection_prefers_portrait(tmp_path, monkeypatch):
    monkeypatch.setattr(stock.env(), "pexels_api_key", "k")
    monkeypatch.setattr(stock.env(), "pixabay_api_key", "")
    data = {"videos": [
        {"id": 1, "duration": 10, "url": "u1", "user": {"name": "Ana", "url": "a"},
         "video_files": [{"file_type": "video/mp4", "width": 1920, "height": 1080, "link": "L1"}]},
        {"id": 2, "duration": 10, "url": "u2", "user": {"name": "Luis", "url": "l"},
         "video_files": [{"file_type": "video/mp4", "width": 1080, "height": 1920, "link": "L2"}]},
        {"id": 3, "duration": 2, "url": "u3", "user": {"name": "X", "url": "x"},
         "video_files": [{"file_type": "video/mp4", "width": 1080, "height": 1920, "link": "L3"}]},
    ]}

    class _Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, n):
            yield b"x"

    with mock.patch.object(stock.requests, "get", side_effect=lambda url, **kw: _Stream() if kw.get("stream") else _Resp(data)):
        info = stock.find_and_download(["rain night"], 4, tmp_path / "c.mp4", 999, set())
    assert info["source_id"] == "2" and info["author"] == "Luis"
    assert "Luis (Pexels)" in stock.credits(999)


def test_wikimedia_licences():
    assert stock._wiki_license_ok("Public domain")
    assert stock._wiki_license_ok("CC0")
    assert stock._wiki_license_ok("CC BY 4.0")
    assert not stock._wiki_license_ok("CC BY-SA 4.0")
    assert not stock._wiki_license_ok("CC BY-NC 2.0")
    assert not stock._wiki_license_ok("")


def test_pixabay_only(tmp_path, monkeypatch):
    monkeypatch.setattr(stock.env(), "pexels_api_key", "")
    monkeypatch.setattr(stock.env(), "pixabay_api_key", "k")
    data = {"hits": [{"id": 7, "duration": 12, "pageURL": "p", "user": "Marta", "user_id": 1,
                      "videos": {"large": {"url": "L", "width": 1080, "height": 1920}}}]}

    class _S:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, n):
            yield b"x"

    with mock.patch.object(stock.requests, "get", side_effect=lambda url, **kw: _S() if kw.get("stream") else _Resp(data)):
        info = stock.find_and_download(["fog"], 4, tmp_path / "c.mp4", 998, set())
    assert info["source"] == "pixabay" and "Marta (Pixabay)" in stock.credits(998)
