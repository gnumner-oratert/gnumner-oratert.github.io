"""Offline tests for private_submissions.py: real Word/Excel/PDF files, fake Supabase, fake ClamAV."""
import io, json, os, shutil, subprocess, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update(SUPABASE_URL="https://x.supabase.co", SUPABASE_SERVICE_KEY="k")
import private_submissions as P

fails = 0
def check(name, cond, info=""):
    global fails
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else "  -> " + str(info)[:300]))
    fails += 0 if cond else 1

W = tempfile.mkdtemp()
import docx, openpyxl
d = docx.Document(); d.add_heading("Հրավեր", 1); d.add_paragraph("Ինեկո Տեստ ՍՊԸ-ն ձեռք է բերում 40 նոութբուք։ Վերջնաժամկետ՝ 18.12.2026։")
d.save(f"{W}/hraver.docx")
wb = openpyxl.Workbook(); wb.active.append(["Ապրանք", "Քանակ"]); wb.active.append(["Նոութբուք 15.6", 40]); wb.save(f"{W}/specs.xlsx")
for src, fmt in (("hraver.docx", "doc"), ("specs.xlsx", "xls"), ("hraver.docx", "pdf")):
    subprocess.run(["soffice", "--headless", "--convert-to", fmt, "--outdir", W, f"{W}/{src}"], capture_output=True, timeout=180)
# macro-enabled document disguised as .docx
z_in = zipfile.ZipFile(f"{W}/hraver.docx"); buf = io.BytesIO(); z_out = zipfile.ZipFile(buf, "w")
for n in z_in.namelist(): z_out.writestr(n, z_in.read(n))
z_out.writestr("word/vbaProject.bin", b"\xd0\xcf\x11\xe0 fake vba"); z_out.close()
open(f"{W}/macro.docx", "wb").write(buf.getvalue())
pdf = open(f"{W}/hraver.pdf", "rb").read()
open(f"{W}/js.pdf", "wb").write(pdf.replace(b"%%EOF", b"1 0 obj << /S /JavaScript /JS (app.alert(1)) >> endobj\n%%EOF"))
open(f"{W}/fake.pdf", "wb").write(b"MZ\x90\x00 this is an exe")
open(f"{W}/fake.xlsx", "wb").write(b"PK\x03\x04 not really")

rd = lambda n: open(f"{W}/{n}", "rb").read()
check("clean docx passes", P.sniff("hraver.docx", rd("hraver.docx")) == [], P.sniff("hraver.docx", rd("hraver.docx")))
check("clean xlsx passes", P.sniff("specs.xlsx", rd("specs.xlsx")) == [])
check("clean doc (OLE) passes", os.path.exists(f"{W}/hraver.doc") and P.sniff("hraver.doc", rd("hraver.doc")) == [], P.sniff("hraver.doc", rd("hraver.doc")) if os.path.exists(f"{W}/hraver.doc") else "no doc")
check("clean xls (OLE) passes", os.path.exists(f"{W}/specs.xls") and P.sniff("specs.xls", rd("specs.xls")) == [])
check("clean pdf passes", P.sniff("hraver.pdf", pdf) == [])
check("macros in .docx found", any("մակրո" in x for x in P.sniff("macro.docx", rd("macro.docx"))))
check("PDF JavaScript found", any("JavaScript" in x for x in P.sniff("js.pdf", rd("js.pdf"))))
check("exe renamed to .pdf found", any("PDF չէ" in x for x in P.sniff("fake.pdf", rd("fake.pdf"))))
check("broken xlsx found", any("XLSX չէ" in x for x in P.sniff("fake.xlsx", rd("fake.xlsx"))))
check("doc renamed .xls rejected", any("XLS չէ" in x for x in P.sniff("x.xls", pdf)))

out = tempfile.mkdtemp()
for n in ("hraver.docx", "specs.xlsx", "hraver.doc", "specs.xls", "hraver.pdf", "js.pdf"):
    r = P.to_pdf(f"{W}/{n}", out)
    ok = bool(r) and open(r, "rb").read(4) == b"%PDF"
    check(f"to_pdf {n}", ok, r)
    if n == "js.pdf" and r: check("Ghostscript copy has no JavaScript", b"/JavaScript" not in open(r, "rb").read())
P.logo_png = lambda: open("/home/claude/tender-landing/dist/logo-128.png", "rb").read()
xl = P.to_pdf(f"{W}/specs.xlsx", out)
check("brand mark added (Excel copy)", P.brand_pdf(xl) and "GnumnerAI.am" in P.pdf_text(xl), P.pdf_text(xl)[-200:])
txt = P.pdf_text(P.to_pdf(f"{W}/hraver.docx", out))
check("text extracted from converted PDF", "նոութբուք" in txt, txt[:200])

# ---------------- full check with a fake Supabase ----------------
store = {}       # path -> bytes
patched = {}
def fake_download(path): return store[path]
def fake_upload(path, data, ctype="application/pdf"): store[path] = data
def fake_patch(tid, body): patched.setdefault(tid, {}).update(body)
P.download, P.upload, P.patch = fake_download, fake_upload, fake_patch
P.tin_check = lambda tin, co: ("ok", "ԻՆԵԿՈ ՏԵՍՏ ՍՊԸ")
calls = []
def fake_ai(t, texts): calls.append(texts); return {"recommendation": "approve", "summary": "40 նոութբուք", "flags": [], "category": "it"}
P.ai_review = fake_ai
clam = {"rc": 0}
real_which = shutil.which
fake_bin = tempfile.mkdtemp()
open(f"{fake_bin}/clamscan", "w").write('#!/bin/sh\nfor a; do d="$a"; done\nif grep -rq EICAR "$d"; then echo "$d/x: Eicar-Signature FOUND"; exit 1; fi\nexit 0\n')
os.chmod(f"{fake_bin}/clamscan", 0o755)
os.environ["PATH"] = fake_bin + ":" + os.environ["PATH"]

def tender(tid, files):
    for name, data in files: store[f"{tid}/{name}"] = data
    return {"id": tid, "tin": "01234567", "company": "Ինեկո Տեստ ՍՊԸ", "title": "Նոութբուքեր", "category": "office",
            "deadline": "2026-12-18", "description": "", "files": [{"path": f"{tid}/{n}", "name": n, "size": len(d)} for n, d in files]}

t1 = tender("t1", [("1-hraver.docx", rd("hraver.docx")), ("2-specs.xls", rd("specs.xls")), ("3-hraver.pdf", pdf)])
danger, problems, ai, st, reg = P.check_one(t1)
check("clean tender -> review, not blocked", not danger and patched["t1"]["status"] == "review", (danger, problems))
check("every stored copy carries GnumnerAI.am", all(b"GnumnerAI.am" in store[x["path"]] or "GnumnerAI.am" in (lambda f: (open(f, "wb").write(store[x["path"]]), P.pdf_text(f))[1])(tempfile.mktemp(suffix=".pdf")) for x in patched["t1"]["pdfs"]))
check("3 PDF copies stored", len(patched["t1"]["pdfs"]) == 3 and all(store[x["path"]][:4] == b"%PDF" for x in patched["t1"]["pdfs"]), patched["t1"]["pdfs"])
check("PDF names keep original base names", [x["name"] for x in patched["t1"]["pdfs"]] == ["hraver.pdf", "specs.pdf", "hraver.pdf"], [x["name"] for x in patched["t1"]["pdfs"]])
check("AI got the documents' text", calls and any("նոութբուք" in x for _, x in calls[0]), calls[:1])
check("tax ID stored", patched["t1"]["tin_status"] == "ok")

t2 = tender("t2", [("1-macro.docx", rd("macro.docx")), ("2-hraver.pdf", pdf)])
danger, problems, ai, *_ = P.check_one(t2)
check("macro tender blocked, nothing converted, AI not asked", danger and patched["t2"]["status"] == "blocked" and patched["t2"]["pdfs"] == [] and len(calls) == 1, (problems, len(calls)))

t3 = tender("t3", [("1-eicar.pdf", b"%PDF-1.4 X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")])
danger, problems, *_ = P.check_one(t3)
check("virus (ClamAV) blocks", danger and "ClamAV" in problems[0], problems)

t4 = tender("t4", [])
t4["description"] = "Ձեռք ենք բերում 200 կգ սուրճ, առաքում Երևանում, հայտերը՝ էլ. փոստով։"
danger, problems, *_ = P.check_one(t4)
check("text-only tender goes to review", not danger and patched["t4"]["status"] == "review", problems)

# ---------------- e-mails ----------------
sent = []
P.send_mail = lambda to, subj, body, text: sent.append((to, subj, body, text)) or True
P.rows = lambda q: [{"id": "c1", "lang": "ru", "email": "b@x.am", "contact_name": "Анна", "title": "Ноутбуки", "confirm_token": "tok-123"}] if "unconfirmed" in q else []
P.confirmations()
check("confirmation e-mail in buyer's language with /ru/ link", sent and "Подтвердите" in sent[0][1] and "/ru/post-tender.html?confirm=tok-123" in sent[0][2], sent[:1])
sent.clear()
P.rows = lambda q: [{"id": "d1", "lang": "hy", "email": "b@x.am", "contact_name": "Աննա", "title": "Նոութբուք", "status": "rejected",
                     "reject_reason": "Սա վաճառքի առաջարկ է", "category": "it"},
                    {"id": "d2", "lang": "en", "email": "c@x.am", "contact_name": "Ann", "title": "Laptops", "status": "approved", "reject_reason": "", "category": "it"}] if "decided_at" in q else []
P.decisions()
check("rejection mail carries the reason", "Սա վաճառքի առաջարկ է" in sent[0][2] and "չի հրապարակվել" in sent[0][1], sent[:1])
check("approval mail in English", "approved" in sent[1][1], sent[1:2])
sent.clear()
P.rows = lambda q: [{"id": "r1", "lang": "hy", "email": "b@x.am", "contact_name": "Աննա", "title": "Նոութբուք", "sent_count": 37, "category": "it"}] if "sent_count" in q else []
P.reports()
check("report says 37 suppliers", sent and "37" in sent[0][1] and "37" in sent[0][2], sent[:1])
check("category names loaded (hy)", P.cat("it", "hy") != "it" and P.cat("it", "ru") != "it", (P.cat("it", "hy"), P.cat("it", "ru")))

# ---------------- AI text versions: numbers must not change ----------------
t = {"title": "40 նոութբուքի ձեռքբերում", "description": "Нужно 40 ноутбуков 15.6, срок 18.12.2026, гарантия 3 года"}
j = P.guard_texts(t, {"flags": [], "title_hy": "40 նոութբուքի ձեռքբերում", "title_ru": "Закупка 40 ноутбуков", "title_en": "Purchase of 45 laptops",
                      "desc_hy": "Անհրաժեշտ է 40 նոութբուք 15.6, ժամկետը՝ 18.12.2026, երաշխիք 3 տարի", "desc_ru": "Нужно 40 ноутбуков 15.6, срок 18.12.2026, гарантия 3 года",
                      "desc_en": "40 laptops 15.6, deadline December 18, 2026, 3-year warranty"})
check("versions with the same numbers kept", all(k in j for k in ("title_hy", "title_ru", "desc_hy", "desc_ru")), list(j))
check("changed number (45) dropped", "title_en" not in j)
check("re-written date dropped", "desc_en" not in j)
check("admin told what was dropped", any("title_en" in f["text"] and "desc_en" in f["text"] for f in j["flags"]), j["flags"])
j2 = P.guard_texts({"title": "Սուրճ", "description": ""}, {"flags": [], "desc_hy": "հորինված տեքստ", "title_ru": "Кофе"})
check("no description invented when the buyer wrote none", "desc_hy" not in j2 and j2.get("title_ru") == "Кофе", j2)

shutil.rmtree(W, ignore_errors=True)
print("\nFAILURES:", fails); sys.exit(1 if fails else 0)
