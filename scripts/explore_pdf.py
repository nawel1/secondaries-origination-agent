import pdfplumber

with pdfplumber.open("data/raw/operf_pe_2026Q2.pdf") as pdf:
    print(f"{len(pdf.pages)} pages")
    print(pdf.pages[0].extract_text())