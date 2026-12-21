from text_utils import clean_for_speech, clean_transcript, limit_text, split_sentences


def test_clean_markdown_and_code_blocks():
    raw = (
        "## 标题\n\n**重点**：这是[链接](https://example.com)和`code`。\n\n"
        "```python\nprint('hello')\n```\n- 第一点\n- 第二点 😊"
    )
    cleaned = clean_for_speech(raw)
    assert "**" not in cleaned
    assert "https://" not in cleaned
    assert "print('hello')" not in cleaned
    assert "代码块已省略" in cleaned
    assert "😊" not in cleaned
    assert "链接" in cleaned
    assert "第一点" in cleaned and "第二点" in cleaned


def test_clean_empty_or_symbol_only():
    assert clean_for_speech("```\ncode only\n```") == "代码块已省略。"
    assert clean_for_speech("***") == ""
    assert clean_for_speech("😊😊") == ""
    assert clean_for_speech("") == ""


def test_split_first_sentence_is_short():
    text = "你好，我是你的语音助手。今天天气不错，我们聊聊天吧。当然可以。"
    chunks = split_sentences(text)
    assert chunks[0] == "你好，我是你的语音助手。"
    assert "".join(chunks) == text


def test_split_long_sentence_respects_limit():
    text = "下面我为你详细介绍一下这个问题的几个关键点，包括背景、原理、实际应用以及可能遇到的问题和解决办法，希望对你有所帮助。"
    chunks = split_sentences(text)
    assert len(chunks) >= 2
    assert all(len(c) <= 64 for c in chunks)
    assert "".join(chunks) == text


def test_limit_text_stops_on_sentence_boundary():
    text = "第一句话。第二句话。第三句话。"
    assert limit_text(text, 10) == "第一句话。第二句话。"


def test_clean_transcript_collapses_whitespace():
    assert clean_transcript("  你好   世界 \n") == "你好 世界"
    assert clean_transcript(None) == ""