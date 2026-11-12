import docx

doc = docx.Document(r"C:\Users\ASUS\Downloads\Ishaan_Gopalakrishnan_Resume_Updated.docx")
cell1 = doc.tables[0].rows[0].cells[1]

for i in range(3, 10):
    p = cell1.paragraphs[i]
    print(f"P{i}:")
    for r in p.runs:
        font_name = r.font.name
        font_size = r.font.size.pt if r.font.size else None
        color = r.font.color.rgb if r.font.color else None
        bold = r.bold
        italic = r.italic
        safe_text = r.text.encode("ascii", "replace").decode("ascii")
        print(f"   run: text='{safe_text}', bold={bold}, italic={italic}, font={font_name}, size={font_size}, color={color}")
