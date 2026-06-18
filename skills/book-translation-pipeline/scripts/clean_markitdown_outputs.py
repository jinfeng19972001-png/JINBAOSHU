from pathlib import Path
from datetime import datetime
import re

RAW_DIR = Path("01_markitdown_raw")
CLEAN_DIR = Path("02_markitdown_cleaned")
LOG_DIR = Path("03_logs")

CLEAN_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

log_path = LOG_DIR / f"clean_markitdown_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"


def log(msg: str):
    print(msg)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # 修复 PDF/Word 常见断词：counterex-
    # amples -> counterexamples
    text = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)

    # 普通换行不要全部粗暴合并；只清理多余空白
    text = re.sub(r"[ \t]+", " ", text)

    # 把连续 3 个以上空行压缩为 2 个空行
    text = re.sub(r"\n{3,}", "\n\n", text)

    # 尽量把孤立页码行改为统一页码标记
    # 注意：这里只处理明显孤立的一行数字，如 41、42、58、246
    lines = text.split("\n")
    new_lines = []
    nonempty_seen = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped:
            nonempty_seen += 1

        if re.fullmatch(r"\d{1,3}", stripped):
            page_num = int(stripped)
            next_nonempty = ""
            for later in lines[idx + 1:]:
                if later.strip():
                    next_nonempty = later.strip()
                    break
            if nonempty_seen == 1 and 1 <= page_num <= 20 and re.match(r"[A-Z]", next_nonempty):
                new_lines.append(line)
                continue
            if 1 <= page_num <= 300:
                new_lines.append(f"【原文第 {page_num} 页】")
                continue

        new_lines.append(line)

    text = "\n".join(new_lines)

    # 清理页码标记前后的空行
    text = re.sub(r"\n{0,2}(【原文第 \d+ 页】)\n{0,2}", r"\n\n\1\n\n", text)

    # 把明显的尾注引用做最低限度标记：
    # 例如句末的 12、13、¹²、³ 等，不强行插入尾注内容，只标记“尾注”
    # 注意：这一步保守处理，不修改 THN 18、EHU S25、I.iii.14 这类文献编号。
    superscript_map = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
    text = text.translate(superscript_map)

    # 句末紧跟 1-2 位数字，且前面不是 THN/EHU/ECHU/LDH 等缩写时，标为尾注
    citation_abbrevs = r"(THN|EHU|ECHU|LDH|PC|PHK|PP|MFP|NE|E|TIE|DM|DCB|ATHN|EPM|ISM)"
    pattern = re.compile(
        r"([a-zA-Z\)\]”’\"\.。；;:：,，])"
        r"(\d{1,2})(?=(\s|$))"
    )

    def replace_note(m):
        before = m.group(1)
        num = m.group(2)
        prefix = text[max(0, m.start() - 30):m.start()]
        token = prefix + before
        if re.search(rf"{citation_abbrevs}\s*$", token):
            return m.group(0)
        if re.search(r"\b[IVXivx]+(?:\.[ivx]+)+\.$", token):
            return m.group(0)
        return f"{before}（尾注{num}）"

    text = pattern.sub(replace_note, text)

    return text.strip() + "\n"


def main():
    raw_files = sorted(RAW_DIR.glob("*.markitdown.raw.md"))
    if not raw_files:
        log("没有找到 01_markitdown_raw/*.markitdown.raw.md")
        return

    log(f"发现 {len(raw_files)} 个 raw markdown。")
    log("=" * 60)

    for i, raw_path in enumerate(raw_files, start=1):
        out_path = CLEAN_DIR / raw_path.name.replace(".markitdown.raw.md", ".markitdown.cleaned.md")

        log(f"[{i}/{len(raw_files)}] 清理：{raw_path.name}")

        if out_path.exists() and out_path.stat().st_size > 100:
            log(f"  已存在，跳过：{out_path}")
            continue

        text = raw_path.read_text(encoding="utf-8", errors="ignore")
        cleaned = normalize_text(text)
        out_path.write_text(cleaned, encoding="utf-8")

        log(f"  完成：{out_path}，字符数：{len(cleaned)}")

    log("全部清理完成。")
    log(f"日志文件：{log_path}")


if __name__ == "__main__":
    main()
