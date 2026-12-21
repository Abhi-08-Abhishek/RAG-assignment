"""Run the offline OCR and table check with python -m tests.check_docling."""
import time

import pymupdf

from app.core.config import settings
from app.services.documents import parse

if settings.production:
    raise SystemExit("Use a local development environment.")
settings.parser_url = ""
start=time.time()
with pymupdf.open() as doc, pymupdf.open() as original:
    paper=original.new_page(width=650,height=360)
    paper.insert_text((35,85),"TERMINAL DIRECTORY",fontsize=22)
    paper.insert_text((35,142),"The shuttle desk is in Maple Hall.",fontsize=20)
    pix=paper.get_pixmap(matrix=pymupdf.Matrix(2,2))
    page=doc.new_page(width=650,height=360)
    page.insert_image(page.rect,pixmap=pix)
    page=doc.new_page()
    page.insert_text((60,60),"Training records",fontsize=18)
    for y in (110,150,190,230,270):
        page.draw_line((60,y),(500,y))
    for x in (60,270,500):
        page.draw_line((x,110),(x,270))
    for i,(a,b) in enumerate([("Classroom","Capacity (seats)"),("Alder","34"),("Cedar","27"),("Maple","18")]):
        page.insert_text((70,137+40*i),a,fontsize=14)
        page.insert_text((280,137+40*i),b,fontsize=14)
    data=doc.tobytes()
rows,images,pages=parse(data,"docling")
print("Docling offline scan and table", pages, "pages in",round(time.time()-start,2),"seconds")
assert any(n==1 and k=="ocr" and "maple" in t.lower() for n,k,t,m in rows)
assert any(n==2 and k=="table" and "34" in t and "Alder" in t and "seats" in t for n,k,t,m in rows)
