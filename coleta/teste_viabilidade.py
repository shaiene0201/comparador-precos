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
MAX_SITEMAPS_POR_MERCADO = int(os.environ.get("MAX_SITEMAPS", "15"))
SAIDA = Path(os.environ.get("SAIDA", "saida"))

MERCADOS = {
    "continente": "https://www.continente.pt",
    "pingodoce": "https://www.pingodoce.pt",
}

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
    promocao: bool | None = None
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


def extrair(html: str) -> dict:
    """Tenta varios metodos, do mais fiavel ao mais fragil."""
    dados = {"nome": "", "preco": None, "preco_unidade": "", "promocao": None, "metodo": ""}

    # 1. JSON-LD (schema.org Product)
    for bloco in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            obj = json.loads(bloco.strip())
        except json.JSONDecodeError:
            continue
        candidatos = obj if isinstance(obj, list) else obj.get("@graph", [obj]) if isinstance(obj, dict) else []
        for c in candidatos:
            if isinstance(c, dict) and "Product" in str(c.get("@type", "")):
                ofertas = c.get("offers") or {}
                if isinstance(ofertas, list):
                    ofertas = ofertas[0] if ofertas else {}
                preco = ofertas.get("price") or ofertas.get("lowPrice")
                if preco is not None:
                    dados.update(nome=c.get("name", ""), preco=float(str(preco).replace(",", ".")), metodo="json-ld")
                    break
        if dados["preco"] is not None:
            break

    # 2. Meta tags / microdata
    if dados["preco"] is None:
        m = re.search(r'(?:itemprop|property)="(?:price|product:price:amount)"[^>]*content="([^"]+)"', html, re.I) \
            or re.search(r'content="([^"]+)"[^>]*(?:itemprop|property)="(?:price|product:price:amount)"', html, re.I)
        if m:
            dados.update(preco=_numero(m.group(1)), metodo="meta")

    # 3. Classes conhecidas do Continente (Salesforce Commerce Cloud)
    if dados["preco"] is None:
        m = re.search(r'class="[^"]*ct-price-formatted[^"]*"[^>]*>\s*([^<]+)<', html)
        if m:
            dados.update(preco=_numero(m.group(1)), metodo="classe-continente")

    # 4. Ultimo recurso: primeiro valor "x,xx €" da pagina (marcado como fragil)
    if dados["preco"] is None:
        m = re.search(r"(\d+,\d{2})\s*(?:&nbsp;|\xa0|\s)?€", html)
        if m:
            dados.update(preco=_numero(m.group(1)), metodo="regex-fragil")

    if not dados["nome"]:
        m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', html, re.I) \
            or re.search(r"<title>(.*?)</title>", html, re.S | re.I)
        if m:
            dados["nome"] = unescape(m.group(1)).split("|")[0].strip()

    m = re.search(r"(\d+,\d{2})\s*(?:&nbsp;|\xa0|\s)?€\s*/\s*(L|Lt|Kg|kg|un|Un)\b", html)
    if m:
        dados["preco_unidade"] = f"{m.group(1)} €/{m.group(2)}"

    baixo = html.lower()
    dados["promocao"] = any(s in baixo for s in ["promocao", "promoção", "price reduced", "preço anterior", "desconto", "poupe"])
    return dados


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
        d = extrair(resp.text)
        r.nome, r.preco, r.preco_unidade, r.promocao, r.metodo_extracao = (
            d["nome"], d["preco"], d["preco_unidade"], d["promocao"], d["metodo"])
        if r.preco is None:
            r.erro = "pagina obtida mas preco nao extraido"
        print(f"  {alvo}: {r.estado_http} | {r.preco} | {r.metodo_extracao or r.erro}")
        resumo.resultados.append(r)

    return resumo


def escrever_relatorio(resumos: list[ResumoMercado]) -> str:
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    linhas = [f"# Teste de viabilidade da recolha ({agora})", ""]
    for r in resumos:
        ok = sum(1 for x in r.resultados if x.preco is not None)
        fragil = sum(1 for x in r.resultados if x.metodo_extracao == "regex-fragil")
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
        linhas += ["", "| Alvo | HTTP | Nome na pagina | Preco | Por unidade | Promo? | Metodo / erro |", "|---|---|---|---|---|---|---|"]
        for x in r.resultados:
            linhas.append(
                f"| {x.produto_alvo} | {x.estado_http or ''} | {x.nome[:50]} | "
                f"{'' if x.preco is None else f'{x.preco:.2f} €'} | {x.preco_unidade} | "
                f"{'' if x.promocao is None else ('sim' if x.promocao else 'nao')} | {x.metodo_extracao or x.erro} |"
            )
        linhas.append("")
    return "\n".join(linhas)


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    pasta_html = SAIDA / "html"
    pasta_html.mkdir(exist_ok=True)
    cliente = Cliente()

    resumos = []
    for nome, base in MERCADOS.items():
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
