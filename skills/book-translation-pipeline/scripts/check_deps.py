modules = [
    ("pdfplumber", "pdfplumber"),
    ("fitz (PyMuPDF)", "fitz"),
    ("pytesseract", "pytesseract"),
    ("Pillow", "PIL"),
    ("ebooklib", "ebooklib"),
    ("bs4 (BeautifulSoup)", "bs4"),
    ("lxml", "lxml"),
]

for name, mod in modules:
    try:
        m = __import__(mod)
        ver = getattr(m, '__version__', None)
        print(f"OK: {name} imported, version={ver}")
    except Exception as e:
        print(f"MISSING/ERROR: {name} -> {e}")
