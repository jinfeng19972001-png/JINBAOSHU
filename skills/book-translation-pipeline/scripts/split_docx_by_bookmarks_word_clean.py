# -*- coding: utf-8 -*-
"""
split_docx_by_bookmarks_word_clean.py

目的：
    从“分章切分准备版.docx”重新生成一批干净、能被 Microsoft Word 和 Word COM 正常打开的分章 Word 文件。

为什么要用这个脚本：
    之前的脚本直接修改 docx 内部 XML，容易生成“文本能读，但 Word 认为结构损坏”的文件。
    这个脚本不直接改 XML，而是让 Microsoft Word 自己：
        1. 打开原始准备版 Word；
        2. 根据 CH_XX_START / CH_XX_END 书签复制每章内容；
        3. 新建一个空白 Word；
        4. 用 Word 自己的粘贴机制保留原格式；
        5. 另存为标准 .docx；
        6. 再重新打开验证。
    因此生成的文件更适合后面的 Word COM 分页提取和 API 翻译。

运行环境：
    Windows + 已安装 Microsoft Word + Python + pywin32

安装依赖：
    pip install pywin32

使用方法：
    1. 把本脚本放到和“分章切分准备版.docx”同一个文件夹。
    2. 关闭所有 Word 窗口。
    3. 运行：
        python split_docx_by_bookmarks_word_clean.py

生成结果：
    split_chapters_docx_clean/
        01-Introduction.docx
        02-1 Cognition and Imagination.docx
        ...
        11-10 Skepticism and Commitment.docx
        split_report.txt
        verify_report.txt

重要：
    后续翻译脚本里的 INPUT_DIR 应改成：
        INPUT_DIR = "split_chapters_docx_clean"
"""

from __future__ import annotations

import argparse
import re
import shutil
import time
from pathlib import Path


# =========================
# 你主要只需要改这里
# =========================

INPUT_DOCX = "Cognition and Commitment in Humes Philosophy（分章切分准备版）.docx"
OUTPUT_DIR = "split_chapters_docx_clean"

# 是否把书末 Notes 中对应章节的注释附加到每章 Word 末尾。
# 为了后续翻译时能处理原注，建议保持 True。
APPEND_RELATED_NOTES = True

# 如果附加 Notes，是否在正文和 Notes 之间插入分页符。
PAGE_BREAK_BEFORE_NOTES = True

# 生成后是否自动验证每个 docx 能否被 Word 正常打开。
VERIFY_AFTER_SAVE = True

# 是否显示 Word 窗口。调试时可改 True；正常运行建议 False。
VISIBLE_WORD = False


# 章节书签与输出文件名。
# 这些 key 对应源 Word 里的：
#     CH_01_START / CH_01_END
#     CH_02_START / CH_02_END
#     ...
CHAPTERS = [
    {
        "key": "CH_00_INTRO",
        "title": "Introduction",
        "output": "01-Introduction.docx",
        "notes_key": "intro",
    },
    {
        "key": "CH_01",
        "title": "1 Cognition and Imagination",
        "output": "02-1 Cognition and Imagination.docx",
        "notes_key": "1",
    },
    {
        "key": "CH_02",
        "title": "2 The Copy Principle",
        "output": "03-2 The Copy Principle.docx",
        "notes_key": "2",
    },
    {
        "key": "CH_03",
        "title": "3 The Separability Principle",
        "output": "04-3 The Separability Principle.docx",
        "notes_key": "3",
    },
    {
        "key": "CH_04",
        "title": "4 Reason and Induction",
        "output": "05-4 Reason and Induction.docx",
        "notes_key": "4",
    },
    {
        "key": "CH_05",
        "title": "5 Two Definitions of 'Cause'",
        "output": "06-5 Two Definitions of 'Cause'.docx",
        "notes_key": "5",
    },
    {
        "key": "CH_06",
        "title": "6 Liberty and Necessity",
        "output": "07-6 Liberty and Necessity.docx",
        "notes_key": "6",
    },
    {
        "key": "CH_07",
        "title": "7 Miracles",
        "output": "08-7 Miracles.docx",
        "notes_key": "7",
    },
    {
        "key": "CH_08",
        "title": "8 Personal Identity",
        "output": "09-8 Personal Identity.docx",
        "notes_key": "8",
    },
    {
        "key": "CH_09",
        "title": "9 Moral Evaluation",
        "output": "10-9 Moral Evaluation.docx",
        "notes_key": "9",
    },
    {
        "key": "CH_10",
        "title": "10 Skepticism and Commitment",
        "output": "11-10 Skepticism and Commitment.docx",
        "notes_key": "10",
    },
]


# =========================
# 工具函数
# =========================

def norm_text(s: str) -> str:
    if s is None:
        return ""
    s = s.replace("\r", "")
    s = s.replace("\x07", "")
    s = s.replace("\u000b", " ")
    s = s.replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


def short_text(s: str, n: int = 120) -> str:
    s = norm_text(s)
    return s[:n] + ("..." if len(s) > n else "")


def close_doc_safely(doc, save_changes=0) -> None:
    if doc is None:
        return
    try:
        doc.Close(SaveChanges=save_changes)
    except Exception:
        pass


def copy_page_setup(src_section, dst_section) -> None:
    """
    尽量复制页面设置。不是所有属性都一定能赋值，所以逐项 try。
    """
    attrs = [
        "TopMargin", "BottomMargin", "LeftMargin", "RightMargin",
        "HeaderDistance", "FooterDistance", "Gutter",
        "PageWidth", "PageHeight", "Orientation",
        "DifferentFirstPageHeaderFooter",
        "OddAndEvenPagesHeaderFooter",
        "MirrorMargins",
        "SectionStart",
    ]

    for attr in attrs:
        try:
            setattr(dst_section.PageSetup, attr, getattr(src_section.PageSetup, attr))
        except Exception:
            pass


def copy_headers_footers(src_section, dst_section) -> None:
    """
    尽量复制页眉页脚。失败不影响正文切分。
    """
    # wdHeaderFooterPrimary = 1, wdHeaderFooterFirstPage = 2, wdHeaderFooterEvenPages = 3
    for idx in [1, 2, 3]:
        try:
            dst_section.Headers(idx).LinkToPrevious = False
        except Exception:
            pass
        try:
            dst_section.Footers(idx).LinkToPrevious = False
        except Exception:
            pass

        try:
            dst_section.Headers(idx).Range.FormattedText = src_section.Headers(idx).Range.FormattedText
        except Exception:
            pass

        try:
            dst_section.Footers(idx).Range.FormattedText = src_section.Footers(idx).Range.FormattedText
        except Exception:
            pass


def get_bookmark_start(doc, name: str) -> int:
    if not doc.Bookmarks.Exists(name):
        raise RuntimeError(f"源文档缺少书签：{name}")
    return int(doc.Bookmarks(name).Range.Start)


def get_bookmark_range(doc, key: str):
    start_name = key + "_START"
    end_name = key + "_END"
    start = get_bookmark_start(doc, start_name)
    end = get_bookmark_start(doc, end_name)

    if end <= start:
        raise RuntimeError(f"书签范围异常：{key} start={start}, end={end}")

    return doc.Range(Start=start, End=end), start, end


def find_notes_groups(doc) -> dict[str, tuple[int, int, str]]:
    """
    在书末 Notes 中寻找：
        Introduction
        Chapter 1
        Chapter 2
        ...
    返回：
        {
            "intro": (start, end, heading_text),
            "1": (start, end, heading_text),
            ...
        }

    注意：
        这里要求 Notes 是普通正文文本，不要求它有书签。
    """
    notes_start_para_idx = None

    para_count = doc.Paragraphs.Count

    for i in range(1, para_count + 1):
        txt = norm_text(doc.Paragraphs(i).Range.Text)
        if txt == "Notes":
            notes_start_para_idx = i
            break

    if notes_start_para_idx is None:
        return {}

    candidates = []

    for i in range(notes_start_para_idx + 1, para_count + 1):
        para = doc.Paragraphs(i)
        txt = norm_text(para.Range.Text)
        if not txt:
            continue

        key = None

        if txt == "Introduction":
            key = "intro"
        else:
            # 兼容：
            # Chapter 1
            # Chapter I
            # 250 Notes to Pages 97-106 Chapter 5
            m = re.search(r"(?:^|\s)Chapter\s+([0-9]+|[lI])\s*$", txt, flags=re.IGNORECASE)
            if m:
                raw = m.group(1)
                if raw in {"l", "I"}:
                    key = "1"
                else:
                    key = str(int(raw))

        if key is not None:
            candidates.append({
                "key": key,
                "para_index": i,
                "start": int(para.Range.Start),
                "heading": txt,
            })

        # References 出现后，Notes 结束
        if txt == "References":
            candidates.append({
                "key": "__END__",
                "para_index": i,
                "start": int(para.Range.Start),
                "heading": txt,
            })
            break

    groups = {}

    for idx, item in enumerate(candidates):
        if item["key"] == "__END__":
            continue

        if idx + 1 < len(candidates):
            end = candidates[idx + 1]["start"]
        else:
            end = int(doc.Content.End)

        if end > item["start"]:
            groups[item["key"]] = (item["start"], end, item["heading"])

    return groups


def append_range_to_doc(app, dst_doc, src_range, label: str = "") -> None:
    """
    将 src_range 的格式化内容追加到 dst_doc 末尾。
    用复制/粘贴，而不是改 XML。
    """
    # Word 文档的最后一个字符通常是文档结束段落标记，插入点用 End-1 更稳。
    insert_pos = max(0, int(dst_doc.Content.End) - 1)
    target = dst_doc.Range(Start=insert_pos, End=insert_pos)

    src_range.Copy()
    target.PasteAndFormat(16)  # 16 = wdFormatOriginalFormatting


def insert_paragraph_text(dst_doc, text: str, style: str | None = None) -> None:
    insert_pos = max(0, int(dst_doc.Content.End) - 1)
    rng = dst_doc.Range(Start=insert_pos, End=insert_pos)
    rng.InsertAfter(text + "\r")
    if style:
        try:
            rng.Style = style
        except Exception:
            pass


def insert_page_break(dst_doc) -> None:
    # 7 = wdPageBreak
    insert_pos = max(0, int(dst_doc.Content.End) - 1)
    rng = dst_doc.Range(Start=insert_pos, End=insert_pos)
    rng.InsertBreak(7)


def verify_docx_can_open(app, path: Path) -> tuple[bool, str]:
    wdDoNotSaveChanges = 0
    doc = None
    try:
        doc = app.Documents.Open(
            str(path.resolve()),
            ReadOnly=True,
            AddToRecentFiles=False,
            ConfirmConversions=False,
            NoEncodingDialog=True,
            OpenAndRepair=False,
        )
        try:
            page_count = doc.ComputeStatistics(2)  # 2 = wdStatisticPages
        except Exception:
            page_count = "?"
        return True, f"OK，页数={page_count}"
    except Exception as e:
        return False, repr(e)
    finally:
        close_doc_safely(doc, wdDoNotSaveChanges)


# =========================
# 主流程
# =========================

def split_chapters(input_docx: Path, output_dir: Path, visible: bool = False) -> None:
    try:
        import win32com.client as win32
    except ImportError:
        raise RuntimeError("缺少 pywin32。请先运行：pip install pywin32")

    if not input_docx.exists():
        raise FileNotFoundError(f"找不到源 Word 文件：{input_docx}")

    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    app = win32.Dispatch("Word.Application")
    app.Visible = bool(visible)
    app.DisplayAlerts = 0

    wdFormatXMLDocument = 16
    wdDoNotSaveChanges = 0

    src_doc = None
    split_lines = []
    verify_lines = []

    try:
        print("正在打开源 Word 文档……")
        src_doc = app.Documents.Open(
            str(input_docx.resolve()),
            ReadOnly=True,
            AddToRecentFiles=False,
            ConfirmConversions=False,
            NoEncodingDialog=True,
            OpenAndRepair=True,
        )

        try:
            src_doc.Repaginate()
        except Exception:
            pass

        print("正在读取章节书签……")
        chapter_ranges = []

        for ch in CHAPTERS:
            rng, start, end = get_bookmark_range(src_doc, ch["key"])
            preview = short_text(rng.Text, 160)
            chapter_ranges.append((ch, rng, start, end, preview))
            print(f"  {ch['key']}: start={start}, end={end}, {ch['output']}")
            split_lines.append(f"RANGE\t{ch['key']}\t{ch['output']}\tstart={start}\tend={end}\tpreview={preview}")

        notes_groups = {}
        if APPEND_RELATED_NOTES:
            print("正在检测书末 Notes 分组……")
            notes_groups = find_notes_groups(src_doc)
            if notes_groups:
                for k, (s, e, heading) in sorted(notes_groups.items(), key=lambda x: (x[0] != "intro", int(x[0]) if x[0].isdigit() else -1)):
                    print(f"  Notes {k}: start={s}, end={e}, heading={heading}")
                    split_lines.append(f"NOTES\t{k}\tstart={s}\tend={e}\theading={heading}")
            else:
                print("  没有检测到 Notes 分组。")
                split_lines.append("NOTES\tNONE")

        print("\n开始生成干净分章 Word 文件……")

        for idx, (ch, src_range, start, end, preview) in enumerate(chapter_ranges, start=1):
            out_path = output_dir / ch["output"]
            dst_doc = None

            try:
                print(f"\n[{idx}/{len(chapter_ranges)}] 生成：{ch['output']}")

                dst_doc = app.Documents.Add()

                # 复制页面设置和页眉页脚
                try:
                    src_sec = src_range.Sections(1)
                    dst_sec = dst_doc.Sections(1)
                    copy_page_setup(src_sec, dst_sec)
                    copy_headers_footers(src_sec, dst_sec)
                except Exception as e:
                    split_lines.append(f"WARN\t{ch['output']}\t复制页面设置/页眉页脚失败：{repr(e)}")

                # 删除新文档自带空内容
                try:
                    dst_doc.Content.Delete()
                except Exception:
                    pass

                # 复制正文范围
                append_range_to_doc(app, dst_doc, src_range, label=ch["key"])

                # 附加该章 Notes
                notes_appended = "NO"
                note_key = ch.get("notes_key")
                if APPEND_RELATED_NOTES and note_key in notes_groups:
                    n_start, n_end, n_heading = notes_groups[note_key]
                    n_range = src_doc.Range(Start=n_start, End=n_end)

                    if PAGE_BREAK_BEFORE_NOTES:
                        insert_page_break(dst_doc)
                    else:
                        insert_paragraph_text(dst_doc, "")

                    insert_paragraph_text(dst_doc, "Notes")
                    append_range_to_doc(app, dst_doc, n_range, label=f"Notes {note_key}")
                    notes_appended = "YES"

                try:
                    dst_doc.Repaginate()
                except Exception:
                    pass

                dst_doc.SaveAs2(str(out_path.resolve()), FileFormat=wdFormatXMLDocument)
                split_lines.append(f"OK\t{ch['output']}\tbookmark={ch['key']}\tnotes={notes_appended}")

            except Exception as e:
                split_lines.append(f"FAILED\t{ch['output']}\t{repr(e)}")
                print(f"  失败：{e}")

            finally:
                close_doc_safely(dst_doc, wdDoNotSaveChanges)
                time.sleep(0.3)

        # 验证生成文件
        if VERIFY_AFTER_SAVE:
            print("\n开始验证生成的 Word 文件能否正常打开……")
            for ch in CHAPTERS:
                p = output_dir / ch["output"]
                if not p.exists():
                    verify_lines.append(f"FAILED\t{ch['output']}\t文件不存在")
                    continue

                ok, msg = verify_docx_can_open(app, p)
                status = "OK" if ok else "FAILED"
                verify_lines.append(f"{status}\t{ch['output']}\t{msg}")
                print(f"  {status}: {ch['output']} | {msg}")

    finally:
        close_doc_safely(src_doc, wdDoNotSaveChanges)
        try:
            app.Quit()
        except Exception:
            pass

    (output_dir / "split_report.txt").write_text("\n".join(split_lines), encoding="utf-8")
    (output_dir / "verify_report.txt").write_text("\n".join(verify_lines), encoding="utf-8")

    print("\n完成。")
    print(f"输出目录：{output_dir}")
    print(f"切分报告：{output_dir / 'split_report.txt'}")
    print(f"验证报告：{output_dir / 'verify_report.txt'}")
    print("\n下一步：")
    print("1. 手动打开 split_chapters_docx_clean 里的第 2 章、第 7 章、第 10 章测试。")
    print("2. 如果不再弹出修复提示，把翻译脚本 translate_chapter_docx_qwen.py 里的 INPUT_DIR 改为：")
    print('   INPUT_DIR = "split_chapters_docx_clean"')


def main() -> None:
    parser = argparse.ArgumentParser(description="用 Microsoft Word 自己重新生成干净的分章 docx。")
    parser.add_argument("--input", default=INPUT_DOCX, help="源 Word 文件，默认使用脚本顶部 INPUT_DOCX。")
    parser.add_argument("--output", default=OUTPUT_DIR, help="输出目录，默认 split_chapters_docx_clean。")
    parser.add_argument("--visible", action="store_true", help="显示 Word 窗口，便于调试。")
    parser.add_argument("--no-notes", action="store_true", help="不把 Notes 附加到每章末尾。")
    args = parser.parse_args()

    global APPEND_RELATED_NOTES
    if args.no_notes:
        APPEND_RELATED_NOTES = False

    base = Path(__file__).resolve().parent
    input_docx = Path(args.input)
    if not input_docx.is_absolute():
        input_docx = base / input_docx

    output_dir = Path(args.output)
    if not output_dir.is_absolute():
        output_dir = base / output_dir

    split_chapters(input_docx.resolve(), output_dir.resolve(), visible=args.visible or VISIBLE_WORD)


if __name__ == "__main__":
    main()
