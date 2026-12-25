"""Previa do arquivo proprio do Google Shopping (so le paginas publicas; nao envia nada).
Versao A: um item por produto principal (pai). Versao B: um item por sabor, com nome-base/foto/preco/descricao do
pai e o codigo de barras do sabor, agrupados. Uso: python gerar_previa.py (previas) ou python gerar_previa.py docs/google-shopping.xml (publicacao)."""
import csv, html, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import escape

SITE = "https://muscleopen.com.br"
AQUI = Path(__file__).parent
ALERTA = re.compile(r"termog|queima\s+de?\s*gordura|queimador|emagrec|energia\s+(extrema|explosiva)|anaboli", re.I)

# Itens barrados pela politica de suplementos do Google (melatonina etc.): ficam fora do arquivo (autorizado 25/12/2026)
FORA_POLITICA = {
    "koala-sleep-264g", "koala-sleep-dose-unica-10g-chocolate", "melatonin-duo-essential-120caps",
    "melatonin-duo-harmony-essential-120caps", "melatonina-new-millen-spray-30ml-maracuja",
    "melatonina-spray-new-nutrition-30ml-maracuja", "melaton-liquid-dux-nutrition-20ml-maracuja",
    "musclezen-evolue-60-caps", "true-calm-relax-true-source-90caps", "magnesio-inositol-relief-3-0-true-source-350g",
}

# Marca: o arquivo da Mageshop traz o endereco da marca (ex.: dux-nutrition); aqui vira o nome certo
NOMES_MARCA = {
    "integralmedica": "Integralmedica", "max": "Max Titanium", "power": "Power Supplements", "reidrat": "Reidrat Nutrition",
    "probiotica": "Probi\u00f3tica", "essential-nutrition": "Essential Nutrition", "3vs": "3VS", "bsn": "BSN",
    "new-millen": "New Millen", "new-nutrition": "New Nutrition", "dux-nutrition": "Dux Nutrition",
    "demons-lab": "Demons Lab", "under-labz": "Under Labz", "atlhetica": "Atlhetica", "maxxi-ovos": "Maxxi Ovos",
    "proteina-pura": "Prote\u00edna Pura", "one-pharma": "One Pharma", "optimum-nutrition": "Optimum Nutrition",
    "iridium-labs": "Iridium Labs", "dr-peanut": "Dr. Peanut", "mrs-taste": "Mrs Taste", "tok-esportivo": "Tok Esportivo",
    "power1one": "Power1One", "insane-labz": "Insane Labz", "muscletech": "MuscleTech", "black-skull": "Black Skull",
    "natures-best": "Nature\u2019s Best", "true-source": "True Source", "caffeine-army": "Caffeine Army",
    "androtech-lab": "Androtech Lab", "pro-supps": "Pro Supps", "z2": "Z2+", "ast": "AST", "ftw": "FTW", "gu": "GU",
    "nitra-fuze": "Nitra Fuze", "pura-vida": "Puravida", "dark-lab": "Dark Lab", "bodyaction": "Body Action",
    "dragon-pharma": "Dragon Pharma", "alquimia-da-saude": "Alquimia da Sa\u00fade", "maxeffect-pharma": "Maxeffect Pharma",
    "canibal-inc": "Canibal Inc", "shark-pro": "Shark Pro", "mais-mu": "+Mu", "super-nutrition": "Super Nutrition",
    "universal": "Universal Nutrition", "holyfoods": "Holy Foods", "go-up": "Go Up", "elemento-puro": "Elemento Puro",
}


def nome_marca(slug):
    slug = (slug or "").strip()
    if not slug:
        return ""
    return NOMES_MARCA.get(slug.lower()) or re.sub(r"\b[a-z]", lambda m: m.group(0).upper(), slug.replace("-", " "))


def baixar(url):
    for tentativa in (1, 2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 feed-preview"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if tentativa == 2:
                return ""
            time.sleep(3)


class Descricao(HTMLParser):
    """Texto do primeiro bloco com classe conteudoSecao."""
    def __init__(self):
        super().__init__()
        self.nivel, self.pronto, self.ignora, self.partes = 0, False, 0, []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.ignora += 1
        if tag == "div":
            if self.nivel:
                self.nivel += 1
            elif not self.pronto and "conteudoSecao" in (dict(attrs).get("class") or ""):
                self.nivel = 1
        if self.nivel and tag in ("p", "br", "li", "h2", "h3", "tr", "div"):
            self.partes.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.ignora -= 1
        if tag == "div" and self.nivel:
            self.nivel -= 1
            if not self.nivel:
                self.pronto = True

    def handle_data(self, d):
        if self.nivel and not self.ignora:
            self.partes.append(d)


def limpo(t):
    return re.sub(r"\s+", " ", html.unescape(t or "")).strip()


def um(padrao, texto):
    m = re.search(padrao, texto, re.S)
    return limpo(m.group(1)) if m else ""


def ler_pagina(url):
    s = baixar(url)
    d = Descricao()
    d.feed(s)
    img = um(r'id="image-main"[^>]*?src="([^"]+)"', s)
    img = re.sub(r"/cache/\d+/image/(?:\d+x\d*/)?[0-9a-f]{32}/", "/", img)
    if re.search(r"placeholder|no_selection", img):
        img = ""
    return {
        "nome": um(r'<h1 itemprop="name">(.*?)</h1>', s),
        "preco": um(r'itemprop="price">([\d.,]+)<', s),
        "estoque": "in stock" if "schema.org/InStock" in s else "out of stock",
        "foto": img,
        "descricao": (re.sub(r"^Detalhes\s+", "", limpo("".join(d.partes))) or um(r'itemprop="description">(.*?)</div>', s))[:5000],
    }


def ean_valido(x):
    if not re.fullmatch(r"\d{8}|\d{12,14}", x):
        return False
    return sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(reversed(x))) % 10 == 0


def campo(item, nome):
    return um(r"<(?:g:)?%s>(?:<!\[CDATA\[)?(.*?)(?:\]\]>?)?</(?:g:)?%s>" % (nome, nome), item)


def xml(itens, arquivo):
    linhas = ['<?xml version="1.0" encoding="UTF-8"?>', '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0">',
              "<channel>", "<title>Muscle Open Suplementos</title>", f"<link>{SITE}/</link>",
              "<description>Produtos Muscle Open</description>"]
    for i in itens:
        linhas.append("<item>")
        for tag in ("id", "item_group_id", "title", "description", "link", "image_link", "availability", "price",
                    "brand", "condition", "gtin", "identifier_exists"):
            if i.get(tag):
                linhas.append(f"<g:{tag}>{escape(i[tag])}</g:{tag}>")
        linhas.append("</item>")
    linhas += ["</channel>", "</rss>"]
    (AQUI / arquivo).write_text("\n".join(linhas), encoding="utf-8")


def main():
    origem = baixar(SITE + "/xml/mageshop/1-googleshopping.xml")
    brutos = re.findall(r"<item>.*?</item>", origem, re.S)
    filhos, grupos = [], {}
    for b in brutos:
        f = {k: campo(b, k) for k in ("id", "item_group_id", "title", "link", "availability", "brand", "price")}
        filhos.append(f)
        if f["link"].rstrip("/").rsplit("/", 1)[-1] in FORA_POLITICA:
            continue
        grupos.setdefault(f["link"], []).append(f)
    with ThreadPoolExecutor(6) as ex:
        paginas = dict(zip(grupos, ex.map(ler_pagina, grupos)))

    a, b, fora, vistos = [], [], [], set()
    for link, lista in grupos.items():
        p = paginas[link]
        pai = lista[0]["item_group_id"]
        falta = [n for n in ("nome", "preco", "foto", "descricao") if not p[n]]
        if falta:
            fora.append((lista[0]["title"], link, "pagina sem " + ", ".join(falta), len(lista)))
            continue
        base = {"link": link, "image_link": p["foto"], "description": p["descricao"],
                "price": p["preco"].replace(",", "") + " BRL", "brand": nome_marca(lista[0]["brand"]), "condition": "new"}
        unico = dict(base, id=pai or lista[0]["id"], title=p["nome"][:150])
        unico["availability"] = ("in stock" if any(x["availability"] == "in stock" for x in lista)
                                 else "out of stock") if pai else p["estoque"]
        unico.update({"gtin": unico["id"]} if ean_valido(unico["id"]) else {"identifier_exists": "no"})
        a.append(unico)
        for f in lista:
            if f["id"] in vistos:
                continue
            vistos.add(f["id"])
            sabor = dict(base, id=f["id"], title=(f["title"] if pai else p["nome"])[:150],
                         availability=f["availability"], item_group_id=pai)
            sabor.update({"gtin": f["id"]} if ean_valido(f["id"]) else {"identifier_exists": "no"})
            b.append(sabor)

    if len(sys.argv) > 1:  # publicacao automatica: so grava a versao B, e so se a leitura foi confiavel
        sem_pagina = sum(not p["nome"] for p in paginas.values())
        if len(b) < 900 or sem_pagina > len(paginas) * 0.05:
            sys.exit(f"TRAVA: leitura incompleta (itens={len(b)}, paginas sem leitura={sem_pagina}); mantido o anterior")
        Path(sys.argv[1]).resolve().parent.mkdir(parents=True, exist_ok=True)
        xml(b, Path(sys.argv[1]).resolve())
        print(f"publicado: {len(b)} itens; fora: {len(fora)}")
        return

    xml(a, "previa-A-so-principal.xml")
    xml(b, "previa-B-sabores-com-dados-do-principal.xml")
    with open(AQUI / "conferir.csv", "w", newline="", encoding="utf-8-sig") as arq:
        w = csv.writer(arq, delimiter=";")
        w.writerow(["Produto principal", "Preco no site", "Estoque", "Sabores", "Codigo de barras", "Atencao texto",
                    "Link", "Foto"])
        for i in sorted(a, key=lambda x: x["title"].lower()):
            n = len(grupos[i["link"]]) if grupos[i["link"]][0]["item_group_id"] else 0
            m = ALERTA.search(i["title"] + " " + i["description"])
            w.writerow([i["title"], i["price"].replace(" BRL", "").replace(".", ","),
                        "sim" if i["availability"] == "in stock" else "nao", n, i.get("gtin", ""),
                        m.group(0) if m else "", i["link"], i["image_link"]])
        for t, link, motivo, n in fora:
            w.writerow([t, "", "", n, "", "FICOU FORA: " + motivo, link, ""])

    print(f"origem={len(brutos)} paginas={len(grupos)} A={len(a)} B={len(b)} fora={len(fora)}")
    print("A em estoque:", sum(i["availability"] == "in stock" for i in a), "| A com gtin:", sum("gtin" in i for i in a))
    print("B em estoque:", sum(i["availability"] == "in stock" for i in b), "| B com gtin:", sum("gtin" in i for i in b))
    print("alerta de texto (A):", sum(bool(ALERTA.search(i["title"] + " " + i["description"])) for i in a))
    print("desc <100 (A):", sum(len(i["description"]) < 100 for i in a))
    for x in [i for i in a if "vora-pw" in i["link"]][:1]:
        print({k: v[:90] for k, v in x.items()})
    for x in fora[:6]:
        print("fora:", x)


if __name__ == "__main__":
    main()
