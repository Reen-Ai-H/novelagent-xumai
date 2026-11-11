"""超长章节必须再切：整本书只有一个可识别标题时，也要得到一条可用的章节时间轴。"""

from server import ingest

PARA = "她推开窗子，看见院子里的雪已经停了，远处有人在喊她的名字。\n“来了。”她应了一声。\n"


def body(chars: int) -> str:
    return PARA * (chars // len(PARA) + 1)


def test_bare_subtitles_split_an_oversized_chapter():
    text = "第一章—死婴\n" + body(4000) + "开蒙前\n" + body(6000) + "大本堂\n" + body(6000) + "花灯会\n" + body(5000)
    chapters, warnings = ingest.split_chapters_with_warnings(text)
    assert [title for title, _ in chapters] == ["第一章—死婴", "开蒙前", "大本堂", "花灯会"]
    assert warnings == ["「第一章—死婴」过长，已按小标题细分为 4 节。"]
    assert all("开蒙前" not in content for _, content in chapters)  # 小标题行不留在正文里


def test_dialogue_and_sentences_are_not_subtitles():
    assert not ingest._bare_title("“来了。”")
    assert not ingest._bare_title("她应了一声。")
    assert not ingest._bare_title("第二天清晨，雪停了")
    assert not ingest._bare_title("12")
    assert ingest._bare_title("挨打之后")


def test_oversized_chapter_without_subtitles_is_cut_by_length():
    chapters, warnings = ingest.split_chapters_with_warnings("第一章 长夜\n" + body(20000) + "第二章 天明\n" + body(2000))
    titles = [title for title, _ in chapters]
    assert titles[0] == "第一章 长夜（1）" and titles[-1] == "第二章 天明"
    assert len(chapters) >= 4
    assert all(len(content) <= 9000 for _, content in chapters)
    assert warnings and "按长度细分" in warnings[0]


def test_normal_chapters_are_left_alone():
    text = "第一章 初见\n" + body(8000) + "小憩\n" + body(3000) + "第二章 重逢\n" + body(5000)
    chapters, warnings = ingest.split_chapters_with_warnings(text)
    assert [title for title, _ in chapters] == ["第一章 初见", "第二章 重逢"]
    assert warnings == []


def test_short_lines_in_a_row_are_not_treated_as_subtitles():
    poem = "春眠不觉晓\n处处闻啼鸟\n夜来风雨声\n花落知多少\n"
    chapters, _ = ingest.split_chapters_with_warnings("第一章 读诗\n" + body(9000) + poem + body(9000))
    assert all(title.startswith("第一章 读诗") for title, _ in chapters)
