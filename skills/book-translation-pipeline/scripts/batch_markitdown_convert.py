from pathlib import Path
from datetime import datetime
import traceback

try:
    from markitdown import MarkItDown
except ImportError:
    raise SystemExit(
        "没有找到 markitdown。请先运行：python -m pip install -U \"markitdown[all]\""
    )

INPUT_DIR = Path("input_pdfs")
RAW_DIR = Path("01_markitdown_raw")
LOG_DIR = Path("03_logs")

RAW_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

log_path = LOG_DIR / f"markitdown_convert_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"


def log(msg: str):
    print(msg)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def main():
    pdfs = sorted(INPUT_DIR.glob("*.pdf"))
    if not pdfs:
        log("没有在 input_pdfs 文件夹中找到 PDF。")
        return

    md_converter = MarkItDown()

    log(f"发现 {len(pdfs)} 个 PDF。")
    log("=" * 60)

    for i, pdf_path in enumerate(pdfs, start=1):
        out_path = RAW_DIR / f"{pdf_path.stem}.markitdown.raw.md"

        log(f"[{i}/{len(pdfs)}] 处理：{pdf_path.name}")

        if out_path.exists() and out_path.stat().st_size > 100:
            log(f"  已存在，跳过：{out_path}")
            continue

        try:
            result = md_converter.convert(str(pdf_path))
            text = result.text_content or ""

            if not text.strip():
                log("  警告：转换结果为空，可能是扫描图像型 PDF 或解析失败。")

            out_path.write_text(text, encoding="utf-8")
            log(f"  完成：{out_path}，字符数：{len(text)}")

        except Exception as e:
            log(f"  失败：{pdf_path.name}")
            log(str(e))
            log(traceback.format_exc())

        log("-" * 60)

    log("全部处理完成。")
    log(f"日志文件：{log_path}")


if __name__ == "__main__":
    main()
