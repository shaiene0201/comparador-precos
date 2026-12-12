"""
Fase 1 - Teste de viabilidade da recolha de precos (Continente e Pingo Doce).

O que faz:
  1. Le o robots.txt de cada mercado e respeita-o (nunca pede URLs proibidas).
  2. Descobre paginas de produto pelos sitemaps declarados no robots.txt
     (a pesquisa do Continente e proibida no robots.txt, por isso nao a usamos).
  3. Escolhe ate 10 produtos por mercado a partir de palavras-chave.
  4. Busca cada pagina devagar (pausa entre pedidos) e tenta extrair preco,
     preco por unidade e se ha promocao.
  5. Gera resultados.json, resultados.csv e um relatorio.md, e guarda o HTML
     bruto de cada pagina para afinar os extratores depois.

Se um mercado responder com bloqueio (403, 429, captcha), o script NAO tenta
contornar: regista o bloqueio e passa ao proximo mercado.
"""

from __future__ import annotations

import csv
import gzip
import json
import os
import re
import sys
import time
import unicodedata
import urllib.robotparser
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

import requests

USER_AGENT = os.environ.get(
    "USER_AGENT",
    "ComparadorPrecosFamilia/0.1 (teste de viabilidade, uso pessoal)",
)
PAUSA_SEGUNDOS = float(os.environ.get("PAUSA_SEGUNDOS", "3"))
MAX_SITEMAPS_POR_MERCADO = int(os.environ.get("MAX_SITEMAPS", "30"))
SAIDA = Path(os.environ.get("SAIDA", "saida"))

TODOS_MERCADOS = {
    "continente": "https://www.continente.pt",
    "pingodoce": "https://www.pingodoce.pt",
    "auchan": "https://www.auchan.pt",
    "lidl": "https://www.lidl.pt",
}
# mercados que a recolha diaria usa (Mercadona nao tem loja online em Portugal)
MERCADOS = {k: TODOS_MERCADOS[k] for k in ("continente", "pingodoce", "auchan", "lidl")}
# o teste pode correr noutros: MERCADOS_TESTE="auchan,lidl"
MERCADOS_TESTE = {k: TODOS_MERCADOS[k] for k in os.environ.get("MERCADOS_TESTE", "continente,pingodoce").split(",") if k in TODOS_MERCADOS}

# Cada entrada: (nome legivel, palavras que TEM de aparecer no URL, palavras proibidas)
PRODUTOS_ALVO = [
    ("Leite meio-gordo", ["leite", "meio", "gordo"], ["lactose", "chocolate", "soja", "aveia", "amendoa", "arroz", "condensado", "po"]),
    ("Achocolatado", ["achocolatado"], []),
    ("Ice Tea", ["ice", "tea"], []),
    ("Arroz carolino", ["arroz", "carolino"], []),
    ("Esparguete", ["esparguete"], ["molho"]),
    ("Azeite", ["azeite"], ["spray", "atum", "sardinha"]),
    ("Ovos", ["ovos"], ["chocolate", "pascoa"]),
    ("Acucar", ["acucar"], ["sem", "bolo"]),
    ("Cafe moido", ["cafe", "moido"], []),
    ("Iogurte natural", ["iogurte", "natural"], ["liquido"]),
]

SINAIS_BLOQUEIO = ["captcha", "access denied", "acesso negado", "are you a robot", "cf-chl", "perimeterx", "datadome"]


@dataclass
class Resultado:
    mercado: str
    produto_alvo: str
    url: str = ""
    estado_http: int | None = None
    bytes_html: int = 0
    nome: str = ""
    preco: float | None = None
    preco_unidade: str = ""
    embalagem: str = ""
    preco_antes: float | None = None
    promocao: bool | None = None
    promo_texto: str = ""
    categoria: str = ""
    marca: str = ""
    ean: str = ""
    metodo_extracao: str = ""
    erro: str = ""


@dataclass
class ResumoMercado:
    mercado: str
    robots_ok: bool = False
    robots_estado: int | None = None
    sitemaps_encontrados: int = 0
    urls_produto_vistas: int = 0
    bloqueado: bool = False
    nota: str = ""
    resultados: list[Resultado] = field(default_factory=list)


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return texto.lower()


def parece_bloqueio(resp: requests.Response) -> bool:
    if resp.status_code in (401, 403, 429, 503):
        return True
    amostra = resp.text[:5000].lower() if resp.text else ""
    return any(s in amostra for s in SINAIS_BLOQUEIO)


class Cliente:
    def __init__(self) -> None:
        self.sessao = requests.Session()
        self.sessao.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "pt-PT,pt;q=0.9",
        })
        self.ultimo_pedido = 0.0

    def get(self, url: str) -> requests.Response:
        espera = PAUSA_SEGUNDOS - (time.time() - self.ultimo_pedido)
        if espera > 0:
            time.sleep(espera)
        self.ultimo_pedido = time.time()
        return self.sessao.get(url, timeout=30)


def ler_sitemap(cliente: Cliente, url: str) -> tuple[list[str], int | None]:
    resp = cliente.get(url)
    if resp.status_code != 200:
        return [], resp.status_code
    conteudo = resp.content
    if url.endswith(".gz") or conteudo[:2] == b"\x1f\x8b":
        conteudo = gzip.decompress(conteudo)
    texto = conteudo.decode("utf-8", errors="replace")
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", texto), 200


def escolher_produtos(urls: list[str]) -> dict[str, str]:
    escolhidos: dict[str, str] = {}
    for nome, obrigatorias, proibidas in PRODUTOS_ALVO:
        for url in urls:
            caminho = normalizar(urlparse(url).path)
            palavras = set(re.split(r"[^a-z0-9]+", caminho))
            if all(p in palavras for p in obrigatorias) and not any(p in palavras for p in proibidas):
                escolhidos[nome] = url
                break
    return escolhidos


def _numero(texto: str) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d{1,2})?)", texto.replace("\xa0", " "))
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def _texto(fragmento: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", fragmento))).strip()


def _json_ld(html: str) -> dict:
    for bloco in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            obj = json.loads(bloco.strip())
        except json.JSONDecodeError:
            continue
        for c in (obj if isinstance(obj, list) else [obj]):
            if isinstance(c, dict) and "Product" in str(c.get("@type", "")):
                return c
    return {}


def _base(html: str) -> dict:
    ld = _json_ld(html)
    marca = ld.get("brand", {})
    ean = str(ld.get("gtin13") or ld.get("gtin") or ld.get("gtin8") or ld.get("gtin14") or "")
    if not ean:
        m = re.search(r'"(?:ean|gtin13|gtin|barcode)"\s*:\s*"?(\d{8,14})', html, re.I)
        ean = m.group(1) if m else ""
    return {
        "ean": ean,
        "nome": ld.get("name", ""), "marca": marca.get("name", "") if isinstance(marca, dict) else str(marca),
        "preco": None, "preco_antes": None, "preco_unidade": "", "embalagem": "",
        "promocao": False, "promo_texto": "", "categoria": "", "metodo": "", "disponivel": True, "_ld": ld,
    }


def extrair_continente(html: str) -> dict:
    d = _base(html)
    ini = html.find('class="row no-gutters product-detail')
    fim = html.find("ct-pdp--favorite-addCTA", ini)
    bloco = html[ini:fim] if ini >= 0 and fim > ini else ""

    m = re.search(r'pwc-tile--price-primary[^>]*>(.*?)</span>\s*</span>', bloco, re.S)
    if m:
        d["preco"], d["metodo"] = _numero(_texto(m.group(1)).replace(" ", "")), "continente-html"
    elif d["_ld"].get("offers", {}).get("price"):
        d["preco"], d["metodo"] = float(d["_ld"]["offers"]["price"]), "json-ld"

    m = re.search(r'pwc-tile--price-secondary[^"]*">([^<]*)<', bloco)
    if m and _texto(m.group(1)):
        d["preco_unidade"] = _texto(m.group(1))
    m = re.search(r'ct-pdp--unit[^>]*>([^<]+)<', bloco)
    if m:
        d["embalagem"] = _texto(m.group(1)).removeprefix("emb. ")
    m = re.search(r'class="list\s*"[^>]*>(.*?)</div>', bloco, re.S)
    if m and _texto(m.group(1)):
        antes = _texto(m.group(1))
        d["preco_antes"] = _numero(antes.replace("PVPR", ""))
        # PVPR = preco recomendado pelo fabricante, nao e promocao da loja
        if "PVPR" not in antes and d["preco_antes"] and d["preco"] and d["preco_antes"] > d["preco"]:
            d["promocao"], d["promo_texto"] = True, f"antes {antes}"
        elif "PVPR" in antes:
            d["promo_texto"] = f"PVPR {d['preco_antes']:.2f} €" if d["preco_antes"] else ""

    m = re.search(r'data-product-detail-impression="([^"]+)"', html)
    if m:
        try:
            item = json.loads(unescape(m.group(1)))["items"][0]
            d["categoria"] = " > ".join(item[k] for k in ("item_category2", "item_category3", "item_category4") if item.get(k))
            d["marca"] = d["marca"] or item.get("item_brand", "")
        except (json.JSONDecodeError, KeyError, IndexError):
            pass
    return d


def extrair_pingodoce(html: str) -> dict:
    d = _base(html)
    ini = html.find('class="product-unit-measure"')
    fim = html.find("pdp-bottom-bar", ini)
    bloco = html[ini:fim] if ini >= 0 and fim > ini else ""

    m = re.search(r'product-unit-measure">([^<]+)<', bloco)
    if m:
        partes = [p.strip() for p in _texto(m.group(1)).split("|")]
        d["embalagem"] = partes[0]
        if len(partes) > 1:
            d["preco_unidade"] = partes[1]
    if 'class="product-unavailable"' in bloco:
        d["disponivel"] = False
    m = re.search(r'class="sales">\s*<span class="value" content="([\d.]+)"', bloco)
    if m:
        d["preco"], d["metodo"] = float(m.group(1)), "pingodoce-html"
        if d["preco"] == 0:
            d["preco"], d["disponivel"] = None, False
    m = re.search(r'strike-through list">\s*<span class="value" content="([\d.]+)"', bloco)
    if m:
        d["preco_antes"] = float(m.group(1))
    promo = [_texto(x) for x in re.findall(r'product-tile-promo-label"[^>]*alt="([^"]+)"', bloco)]
    promo = [x for x in promo if x.lower() not in ("apenas", "promo", "promoção", "")]
    fim_promo = re.search(r'product-promo-end">([^<]+)<', bloco)
    if fim_promo:
        promo.append(_texto(fim_promo.group(1)))
    if promo or (d["preco_antes"] and d["preco"] and d["preco_antes"] > d["preco"]):
        d["promocao"], d["promo_texto"] = True, " · ".join(promo)
    m = re.search(r"/produtos/(.+)/[^/]+\.html", str(d["_ld"].get("@id", "")))
    if m:
        d["categoria"] = " > ".join(p.replace("-", " ").replace("%E2%80%8B", "") for p in m.group(1).split("/"))
    return d


def extrair_generico(html: str) -> dict:
    """Para mercados ainda sem extrator proprio (teste): JSON-LD, meta tags e, por ultimo, texto."""
    d = _base(html)
    ld = d["_ld"]
    of = ld.get("offers") or {}
    if isinstance(of, list):
        of = of[0] if of else {}
    if of.get("price") not in (None, ""):
        d["preco"], d["metodo"] = _numero(str(of["price"])), "json-ld"
        if "OutOfStock" in str(of.get("availability", "")):
            d["disponivel"] = False
    if d["preco"] is None:
        m = re.search(r'(?:itemprop|property)="(?:price|product:price:amount)"[^>]*content="([^"]+)"', html, re.I)
        if m:
            d["preco"], d["metodo"] = _numero(m.group(1)), "meta"
    if d["preco"] is None:
        m = re.search(r'"price"\s*:\s*"?(\d+[.,]\d{2})', html)
        if m:
            d["preco"], d["metodo"] = _numero(m.group(1)), "json-na-pagina"
    if not d["nome"]:
        m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', html, re.I) or re.search(r"<title>(.*?)</title>", html, re.S | re.I)
        d["nome"] = _texto(m.group(1)).split("|")[0].strip() if m else ""
    m = re.search(r"(\d+[.,]\d{2})\s*(?:&nbsp;|\xa0|\s)?€\s*/\s*(L|Lt|Kg|kg|un|Un)\b", html)
    if m:
        d["preco_unidade"] = f"{m.group(1)} €/{m.group(2)}"
    baixo = html.lower()
    d["promocao"] = bool(re.search(r'class="[^"]*(?:strike|was-price|old-price|price--old|m-price__rrp)', baixo))
    return d


def extrair_auchan(html: str) -> dict:
    d = _base(html)
    ld = d["_ld"]
    of = ld.get("offers") or {}
    if isinstance(of, list):
        of = of[0] if of else {}
    if of.get("price") not in (None, ""):
        d["preco"], d["metodo"] = _numero(str(of["price"])), "auchan-json-ld"
    if "OutOfStock" in str(of.get("availability", "")):
        d["disponivel"] = False
    if d["nome"]:
        d["nome"] = d["nome"].strip().title().replace(" Uht ", " UHT ")
    # o nome traz o tamanho ("LEITE AGROS UHT MEIO GORDO 1L"); a embalagem sai dai
    m = re.search(r"(\d+\s*[xX]\s*)?\d+(?:[.,]\d+)?\s*(?:ml|cl|lt?|kg|gr?)\b", d["nome"], re.I)
    if m:
        d["embalagem"] = m.group(0)
    m = re.search(r"/pt/(.+)/[^/]+/\d+\.html", str(ld.get("@id", "")))
    if m:
        d["categoria"] = " > ".join(x.replace("-", " ") for x in m.group(1).split("/")[1:])
    m = re.search(r'auc-measures--price-per-unit">([^<]+)<', html)
    if m:
        d["preco_unidade"] = _texto(m.group(1)).replace(".", ",")
    ini = html.find("auc-pdp__units")
    if ini > 0:
        m = re.search(r'strike-through value" content="([\d.]+)"', html[ini:ini + 6000])
        if m:
            d["preco_antes"] = float(m.group(1))
    promo = []
    m = re.search(r'auc-pdp__promo">(.*?)</div>', html, re.S)
    if m and _texto(m.group(1)):
        promo.append(_texto(m.group(1)))
    validade = of.get("priceValidUntil")
    if (promo or (d["preco_antes"] and d["preco"] and d["preco_antes"] > d["preco"])):
        d["promocao"] = True
        if validade:
            a, mes, dia = str(validade)[:10].split("-")
            promo.append(f"até {dia}/{mes}")
    d["promo_texto"] = " · ".join(promo)
    return d


def extrair_lidl(html: str) -> dict:
    d = _base(html)
    ld = d["_ld"]
    ini = html.find("buybox-one__price")
    # os icones (svg) ocupam muito espaco; tira-os antes de procurar o preco
    bloco = re.sub(r"<svg.*?</svg>", "", html[ini:ini + 40000], flags=re.S)[:8000] if ini > 0 else ""
    m = re.search(r'ods-price__value"[^>]*>\s*([\d.,]+)\s*<', bloco)
    if m:
        d["preco"], d["metodo"] = _numero(m.group(1)), "lidl-html"
    else:
        of = ld.get("offers") or {}
        if isinstance(of, list):
            of = of[0] if of else {}
        if of.get("price") not in (None, ""):
            d["preco"], d["metodo"] = _numero(str(of["price"])), "json-ld"
    m = re.search(r'heading__title"[^>]*>([^<]+)<', html)
    if m:
        d["nome"] = _texto(m.group(1))
    m = re.search(r'heading__brand"[^>]*>([^<]+)<', html)
    if m:
        d["marca"] = _texto(m.group(1))
    m = re.search(r'ods-price__footer".*?block-text"[^>]*>([^<]+)<', bloco, re.S)
    if m:
        d["embalagem"] = re.sub(r"^(cada\s+)?emb\.\s*", "", _texto(m.group(1)), flags=re.I)
    m = re.search(r"(\d+\s*(?:L|kg|g|ml|un))\s*=\s*([\d.,]+)", _texto(bloco))
    if m:
        d["preco_unidade"] = f"{m.group(2)} €/{m.group(1).split()[-1]}"
    m = re.search(r'ods-price__stroke-price"[^>]*>(.*?)</div>', bloco, re.S)
    if m:
        antes = _texto(m.group(1))
        d["preco_antes"] = _numero(antes)
        if "recomendado" in antes.lower():
            d["promo_texto"] = f"PVP recomendado {d['preco_antes']:.2f} €".replace(".", ",") if d["preco_antes"] else ""
        elif d["preco_antes"] and d["preco"] and d["preco_antes"] > d["preco"]:
            d["promocao"], d["promo_texto"] = True, f"antes {antes}"
    if "lidl-plus-hint" in bloco:   # preco com o cartao Lidl Plus (o equivalente ao cartao de fidelizacao)
        desc = re.search(r'box-content-text-el"[^>]*>([^<]+)<', bloco)
        d["promocao"] = True
        d["promo_texto"] = "com Lidl Plus" + (f" {_texto(desc.group(1))}" if desc else "")
    m = re.search(r'class="[^"]*ribbon[^"]*"[^>]*>([^<]{3,60})<', bloco)
    if m and re.search(r"\d|%|promo", m.group(1), re.I):
        d["promocao"] = True
        d["promo_texto"] = " · ".join(x for x in (d["promo_texto"], _texto(m.group(1))) if x)
    if isinstance(d.get("ean"), str) and d["ean"].startswith("["):
        d["ean"] = re.sub(r"[^\d]", "", d["ean"])[:13]
    return d


EXTRATORES = {"continente": extrair_continente, "pingodoce": extrair_pingodoce,
              "auchan": extrair_auchan, "lidl": extrair_lidl}


def testar_mercado(cliente: Cliente, nome: str, base: str, pasta_html: Path) -> ResumoMercado:
    resumo = ResumoMercado(mercado=nome)
    robots_url = f"{base}/robots.txt"
    print(f"\n=== {nome} ===")

    try:
        resp = cliente.get(robots_url)
    except requests.RequestException as e:
        resumo.nota = f"Falha de rede ao ler robots.txt: {e}"
        return resumo
    resumo.robots_estado = resp.status_code
    if parece_bloqueio(resp):
        resumo.bloqueado = True
        resumo.nota = f"robots.txt respondeu {resp.status_code} com sinais de bloqueio. Parei aqui."
        return resumo
    if resp.status_code != 200:
        resumo.nota = f"robots.txt respondeu {resp.status_code}; sem regras, nao avanco."
        return resumo

    resumo.robots_ok = True
    regras = urllib.robotparser.RobotFileParser()
    regras.parse(resp.text.splitlines())
    sitemaps = [l.split(":", 1)[1].strip() for l in resp.text.splitlines() if l.lower().startswith("sitemap:")]
    # Prioriza sitemaps com "product"/"produto" no nome
    sitemaps.sort(key=lambda s: 0 if re.search(r"produ", s, re.I) else 1)
    resumo.sitemaps_encontrados = len(sitemaps)
    print(f"robots.txt OK, {len(sitemaps)} sitemaps declarados")

    urls_produto: list[str] = []
    fila = list(sitemaps)
    lidos = 0
    while fila and lidos < MAX_SITEMAPS_POR_MERCADO:
        sm = fila.pop(0)
        if not regras.can_fetch(USER_AGENT, sm):
            continue
        try:
            locs, estado = ler_sitemap(cliente, sm)
        except requests.RequestException as e:
            print(f"  sitemap falhou: {sm} ({e})")
            continue
        lidos += 1
        if estado != 200:
            print(f"  sitemap {estado}: {sm}")
            continue
        sub = [l for l in locs if re.search(r"\.xml(\.gz)?$", l)]
        paginas = [l for l in locs if l not in sub]
        fila = [s for s in sub if re.search(r"produ", s, re.I)] + fila + [s for s in sub if not re.search(r"produ", s, re.I)]
        urls_produto.extend(paginas)
        if len(escolher_produtos(urls_produto)) == len(PRODUTOS_ALVO):
            break

    resumo.urls_produto_vistas = len(urls_produto)
    escolhidos = escolher_produtos(urls_produto)
    print(f"{len(urls_produto)} URLs vistas nos sitemaps; {len(escolhidos)} produtos-alvo encontrados")

    for alvo, _, _ in PRODUTOS_ALVO:
        r = Resultado(mercado=nome, produto_alvo=alvo, url=escolhidos.get(alvo, ""))
        if not r.url:
            r.erro = "nao encontrado no sitemap"
            resumo.resultados.append(r)
            continue
        if not regras.can_fetch(USER_AGENT, r.url):
            r.erro = "proibido pelo robots.txt (nao pedido)"
            resumo.resultados.append(r)
            continue
        try:
            resp = cliente.get(r.url)
        except requests.RequestException as e:
            r.erro = f"rede: {e}"
            resumo.resultados.append(r)
            continue
        r.estado_http, r.bytes_html = resp.status_code, len(resp.content)
        (pasta_html / f"{nome}-{normalizar(alvo).replace(' ', '-')}.html").write_text(resp.text, encoding="utf-8")
        if parece_bloqueio(resp):
            r.erro = "bloqueio detetado"
            resumo.resultados.append(r)
            resumo.bloqueado = True
            resumo.nota = f"Bloqueio em pagina de produto ({resp.status_code}). Parei este mercado sem tentar contornar."
            break
        d = EXTRATORES[nome](resp.text)
        for campo in ("nome", "preco", "preco_unidade", "embalagem", "preco_antes", "promocao", "promo_texto", "categoria", "marca", "ean"):
            setattr(r, campo, d[campo])
        r.metodo_extracao = d["metodo"]
        if not d["disponivel"]:
            r.erro = "sem preco (indisponivel online)"
        elif r.preco is None:
            r.erro = "pagina obtida mas preco nao extraido"
        print(f"  {alvo}: {r.estado_http} | {r.preco} | {r.metodo_extracao or r.erro}")
        resumo.resultados.append(r)

    return resumo


def escrever_relatorio(resumos: list[ResumoMercado]) -> str:
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    linhas = [f"# Teste de viabilidade da recolha ({agora})", ""]
    for r in resumos:
        ok = sum(1 for x in r.resultados if x.preco is not None)
        fragil = 0
        veredito = (
            "BLOQUEADO" if r.bloqueado else
            "SEM ACESSO" if not r.robots_ok else
            f"{ok}/{len(PRODUTOS_ALVO)} precos extraidos" + (f" ({fragil} por regex fragil)" if fragil else "")
        )
        linhas += [
            f"## {r.mercado}: {veredito}", "",
            f"- robots.txt: {r.robots_estado} | sitemaps: {r.sitemaps_encontrados} | URLs de produto vistas: {r.urls_produto_vistas}",
        ]
        if r.nota:
            linhas.append(f"- Nota: {r.nota}")
        com_ean = sum(1 for x in r.resultados if x.ean)
        linhas.append(f"- Codigo de barras (EAN) visivel em {com_ean} de {sum(1 for x in r.resultados if x.estado_http == 200)} paginas")
        linhas += ["", "| Alvo | Nome na pagina | Marca | Embalagem | Preco | Por unidade | Promo | EAN | Metodo / erro |",
                   "|---|---|---|---|---|---|---|---|---|"]
        for x in r.resultados:
            promo = (f"sim ({x.promo_texto})" if x.promo_texto else "sim") if x.promocao else (x.promo_texto or "nao")
            linhas.append(
                f"| {x.produto_alvo} | {x.nome[:45]} | {x.marca} | {x.embalagem} | "
                f"{'' if x.preco is None else f'{x.preco:.2f} €'} | {x.preco_unidade} | "
                f"{promo} | {x.ean} | {x.metodo_extracao or x.erro} |"
            )
        linhas.append("")
    return "\n".join(linhas)


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    pasta_html = SAIDA / "html"
    pasta_html.mkdir(exist_ok=True)
    cliente = Cliente()

    resumos = []
    for nome, base in MERCADOS_TESTE.items():
        try:
            resumos.append(testar_mercado(cliente, nome, base, pasta_html))
        except Exception as e:  # um mercado nunca derruba o outro
            resumos.append(ResumoMercado(mercado=nome, nota=f"Erro inesperado: {e!r}"))

    todos = [asdict(x) for r in resumos for x in r.resultados]
    (SAIDA / "resultados.json").write_text(
        json.dumps([{**asdict(r), "resultados": None} for r in resumos] + todos, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with open(SAIDA / "resultados.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(Resultado.__dataclass_fields__))
        w.writeheader()
        w.writerows(todos)

    relatorio = escrever_relatorio(resumos)
    (SAIDA / "relatorio.md").write_text(relatorio, encoding="utf-8")
    resumo_gh = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo_gh:
        with open(resumo_gh, "a", encoding="utf-8") as f:
            f.write(relatorio)
    print("\n" + relatorio)
    return 0


if __name__ == "__main__":
    sys.exit(main())
