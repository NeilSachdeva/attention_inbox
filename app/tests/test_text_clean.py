from app.services.text_clean import clean_for_llm


def test_text_clean_strips_signature_and_quotes():
    raw = """Thanks for the note.

--
Neil

On Jan 1, 2026, Alex wrote:
> Prior thread
"""
    cleaned = clean_for_llm(raw)
    assert "Neil" not in cleaned
    assert "Prior thread" not in cleaned
    assert "Thanks for the note." in cleaned
