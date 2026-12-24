"""Region (marz) of a procurement notice, for showing it in alerts and pages (later also for a region filter).

region_of() returns one of REGIONS' keys, or "" when the region is not clear (a national body with no delivery place
named, a buyer whose name and address name no place). Order:
  1. the delivery place written in the documents ("մատակարարման վայրը՝ ...", "... հասցեն՝ ...");
  2. the buyer's name and the notice title ("Արտաշատի թիվ 2 դպրոց", "Սյունիքի մարզպետարան");
  3. the buyer's address from the invitation ("որը գտնվում է ք. Երևան, ... հասցեում"), except for national bodies,
     whose own address says nothing about where the goods go.
Matching is case-sensitive (place names are capitalized; "սպիտակ թուղթ" is not Spitak), but words in capitals are
folded first (ԵՐԵՎԱՆԻ → Երեվանի) and «և» is spelled out, so ԵՐԵՎԱՆԻ, Երևանի and Երեվանի all match.
"""
import re

REGIONS = {
    "yerevan":     {"hy": "Երևան",       "ru": "Ереван",       "en": "Yerevan"},
    "aragatsotn":  {"hy": "Արագածոտն",   "ru": "Арагацотн",    "en": "Aragatsotn"},
    "ararat":      {"hy": "Արարատ",      "ru": "Арарат",       "en": "Ararat"},
    "armavir":     {"hy": "Արմավիր",     "ru": "Армавир",      "en": "Armavir"},
    "gegharkunik": {"hy": "Գեղարքունիք", "ru": "Гегаркуник",   "en": "Gegharkunik"},
    "kotayk":      {"hy": "Կոտայք",      "ru": "Котайк",       "en": "Kotayk"},
    "lori":        {"hy": "Լոռի",        "ru": "Лори",         "en": "Lori"},
    "shirak":      {"hy": "Շիրակ",       "ru": "Ширак",        "en": "Shirak"},
    "syunik":      {"hy": "Սյունիք",     "ru": "Сюник",        "en": "Syunik"},
    "tavush":      {"hy": "Տավուշ",      "ru": "Тавуш",        "en": "Tavush"},
    "vayots_dzor": {"hy": "Վայոց ձոր",   "ru": "Вайоц Дзор",   "en": "Vayots Dzor"},
}
UNCLEAR = {"hy": "մարզը պարզ չէ", "ru": "регион не указан", "en": "region unclear"}


def _n(s):
    """«և» spelled out, and words in capitals folded to a capital + small letters."""
    s = (s or "").replace("և", "եվ")
    return re.sub(r"[Ա-Ֆ]{2,}", lambda m: m.group(0)[0] + m.group(0)[1:].lower(), s)


# A place whose name is also a common word or a surname (Սպիտակ "white", Ագարակ "farm", Թումանյանի անվան դպրոց in
# Yerevan) only counts in the genitive, before "քաղաք/համայնք", or after "ք." / "գ.", and never before "անվան".
def _strict(name):
    return (rf"(?:(?<![.Ա-ֆ])(?<!\.\s){name}(?:ի(?![Ա-ֆ])(?!\s+անվան)|\s+(?:քաղաք|համայնք|խոշորացված))"
            rf"|(?:ք|գ)\.\s?{name}(?!ի\s+անվան))")


_P = {
    "yerevan": r"Երևան|Աջափնյակ|Արաբկիր|Դավթաշեն|Էրեբունի|Մալաթիա-?Սեբաստիա|Նոր Նորք|Նորք-Մարաշ|Նուբարաշեն|Շենգավիթ|Քանաքեռ-?Զեյթուն"
               r"|Կենտրոն(?:ի)?\s+վարչական|(?<![Ա-ֆ])Ավան(?:ի)?(?![Ա-ֆ])",
    "aragatsotn": r"Արագածոտն|Աշտարակ|Ապարան|Թալին|Օշական|Ծաղկահովիտ|Ալագյազ|Աղձք|" + _strict("Արագած"),
    "ararat": r"Արարատ(?:ի)?\s+մարզ|Արտաշատ|Մասիս|Վեդ(?:ի|ու)(?![Ա-ֆ])|Այգավան|Ուրցաձոր|Նոր Խարբերդ|Արմաշ|" + _strict("Արարատ"),
    "armavir": r"Արմավիր|Էջմիած(?:ի)?ն|Վաղարշապատ|Մեծամոր|Ֆերիկ|Փարաքար|Մուսալեռ|ՀԱԷԿ|ատոմային\s+էլեկտրակայան|"
               + _strict("Բաղրամյան") + "|" + _strict("Խոյ"),
    "gegharkunik": r"Գեղարքունիք|Գավառ|Սևան(?!ա\s+լճ)|Մարտուն(?:ի|ու)|Վարդենիս|Ճամբարակ|Շողակաթ|Վարդենիկ",
    "kotayk": r"Կոտայք|Հրազդան|Չարենցավան|Եղվարդ|Նոր Հաճն|Ծաղկաձոր|Բյուրեղավան|Ջրվեժ|Արզնի|Բալահովիտ|"
              + "|".join(_strict(x) for x in ("Աբովյան", "Նաիրի", "Ակունք", "Գառնի")),
    "lori": r"Լոռ(?:ի|ու)|Վանաձոր|Ալավերդ(?:ի|ու)|Ստեփանավան|Տաշիր|Ախթալ|Շնող|Գյուլագարակ|Ֆիոլետով|"
            + _strict("Սպիտակ") + "|" + _strict("Թումանյան"),
    "shirak": r"Շիրակ|Գյումր(?:ի|ու)|Արթիկ|Մարալիկ|Ամասիա|Աշոցք|Ախուրյան|Ախուրիկ|" + _strict("Անի"),
    "syunik": r"Սյունիք|Կապան|Գորիս|Սիսիան|Մեղր(?:ի|ու)(?![Ա-ֆ])|Քաջարան|Տաթև|Քարահունջ|Գորայք|"
              + "|".join(_strict(x) for x in ("Ագարակ", "Տեղ", "Դաստակերտ")),
    "tavush": r"Տավուշ|Իջևան|Դիլիջան|Նոյեմբերյան|Կողբ|Սարիգյուղ|Աչաջուր|" + _strict("Բերդ"),
    "vayots_dzor": r"Վայոց\s+ձոր|Եղեգնաձոր|Ջերմուկ|Զառիթափ|Գլաձոր|Մալիշկա|" + "|".join(_strict(x) for x in ("Վայք", "Արենի")),
}
_RX = {k: re.compile(_n(v)) for k, v in _P.items()}
NATIONAL = re.compile(r"նախարարություն|կոմիտե|վարչապետի|աշխատակազմ|ազգային ժողով|կենտրոնական բանկ|դատախազություն|քննչական|"
                      r"սահմանադրական|վճռաբեկ|հայփոստ|միասնական սոցիալական|էլեկտրական ցանցեր|գազպրոմ|քրեակատարողական|"
                      r"հայանտառ|էլեկտրաէներգետիկական համակարգի|հարկադիր կատարում|ոստիկանություն|փրկարար|վերահսկողական|"
                      r"տեսչական մարմին|հանրապետական|հանձնաժողով|ապահովագրության հիմնադրամ")
# "Երևանի պետական համալսարանի Իջևանի մասնաճյուղ": the branch's own place wins over the parent's
_BRANCH = re.compile(r"([^\s,«»]+)\s+(?:մասնաճյուղ|տարածքային\s+(?:ստորաբաժանում|բաժին|կենտրոն))")
_DELIVERY = re.compile(r"(?:մատակարարման|ծառայության\s+մատուցման|աշխատանքների\s+կատարման|առաքման)\s+(?:վայր|հասցե)[^\n]{0,220}", re.I)


def _match(text):
    """The region named first in already normalized text, or ""."""
    best = None
    for k, rx in _RX.items():
        m = rx.search(text)
        if m and (best is None or m.start() < best[0]): best = (m.start(), k)
    return best[1] if best else ""


def delivery_places(text, n=4):
    """Up to n short snippets of the documents that state the delivery / work place (kept in the record)."""
    return " | ".join(re.sub(r"\s+", " ", m.group(0)) for m in list(_DELIVERY.finditer((text or "")[:300000]))[:n])


def region_of(cust="", title="", addr="", text=""):
    for m in _DELIVERY.finditer(_n((text or "")[:60000])):
        r = _match(m.group(0))
        if r: return r
    name = _n(f"{cust or ''} {title or ''}")
    for m in _BRANCH.finditer(name):
        r = _match(m.group(1))
        if r: return r
    r = _match(name)
    if r: return r
    if addr and not NATIONAL.search((cust or "").lower()):
        return _match(_n(addr))
    return ""


def region_name(code, lang="hy"):
    return (REGIONS.get(code) or UNCLEAR)[lang if lang in UNCLEAR else "hy"]
