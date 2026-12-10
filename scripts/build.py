#!/usr/bin/env python3
"""site/index.html: the old public digest moved to gnumnerai.am/gnumner/ (by industry, by day, by buyer).

The page now only sends visitors and search engines there (canonical + immediate refresh), so the two sites
do not compete in search. site/data/ (used by gnumnerai.am) is untouched. The old renderer is kept as
scripts/template.html in case it is needed again.
"""
import os
here = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(here, "..", "site"), exist_ok=True)
TARGET = "https://gnumnerai.am/gnumner/"
page = f"""<!DOCTYPE html>
<html lang="hy"><head><meta charset="utf-8">
<title>Պետական գնումներ Հայաստանում — GnumnerAI</title>
<link rel="canonical" href="{TARGET}">
<meta http-equiv="refresh" content="0; url={TARGET}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<script>location.replace("{TARGET}" + location.hash);</script>
</head><body style="font-family:system-ui,sans-serif;padding:40px">
<p>Գնումների օրաթերթը տեղափոխվել է՝ <a href="{TARGET}">gnumnerai.am/gnumner</a></p>
</body></html>
"""
open(os.path.join(here, "..", "site", "index.html"), "w", encoding="utf8").write(page)
print("site/index.html -> redirect to", TARGET)
