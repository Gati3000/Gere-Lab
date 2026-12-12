import re
from urllib.parse import quote

SITES = (
    ("Google", "https://www.google.com/search?q={}"),
    ("Recambiofácil", "https://www.recambiofacil.com/login/index"),
    ("Allegro Business", "https://business.allegro.pl/listing?string={}"),
    ("Amazon", "https://www.amazon.es/s?k={}"),
    ("eBay", "https://www.ebay.com/sch/i.html?_nkw={}"),
    ("Autodoc", "https://www.autodoc.es/search?keyword={}"),
)

PATTERN = re.compile(r"^[A-Z0-9]{4,25}$")


def clean(reference):
    return re.sub(r"[\s\-./]", "", str(reference or "")).upper()


def build(reference):
    reference = clean(reference)
    if not PATTERN.match(reference):
        raise ValueError("bad reference")
    return [{"name": name, "url": url.format(quote(reference))} for name, url in SITES]
