from app.pipeline import subtitles


def _al(text, step=0.1):
    chars = list(text)
    st = [i * step for i in range(len(chars))]
    return {"characters": chars, "character_start_times_seconds": st, "character_end_times_seconds": [s + step for s in st]}


def test_words_and_chunks(tmp_path):
    words = subtitles.words_from_alignment(_al("Este caso permaneció sin resolver durante décadas. Nadie sabía nada."))
    assert [w.text for w in words][:3] == ["Este", "caso", "permaneció"]
    groups = subtitles.chunk(words)
    assert all(len(g) <= 3 for g in groups)
    assert any(g[-1].text == "décadas." for g in groups)  # rompe en la puntuación
    n = subtitles.build_ass(words, ["décadas"], tmp_path / "s.ass", total_duration=10)
    txt = (tmp_path / "s.ass").read_text()
    assert n == len(words) + 1
    assert subtitles.RED in txt and "DÉCADAS" in txt


def test_find_phrase():
    words = subtitles.words_from_alignment(_al("En 1947, en Los Ángeles, apareció un caso que nadie olvidó"))
    assert subtitles.find_phrase_start(words, "Los Ángeles, apareció", 0) == 3
    assert subtitles.find_phrase_start(words, "frase inexistente", 0) is None
