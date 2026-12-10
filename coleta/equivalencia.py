"""
Fase 2 - Equivalencia de produtos.

Liga um item generico da lista ("leite meio-gordo") aos produtos reais de cada
mercado, usando:
  - a categoria que o proprio site informa;
  - o nome do produto;
  - o tamanho da embalagem (volume/peso por unidade e numero de unidades).

Sem IA por agora: as categorias dos sites resolvem a maior parte. Casos
duvidosos ficam marcados com "certeza baixa" em vez de entrarem calados.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


def norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9.,x ]+", " ", texto.lower())


# ---------------------------------------------------------------- embalagem

@dataclass
class Embalagem:
    unidades: int          # 1 = individual, >1 = pack
    qtd_unidade: float     # em L ou kg
    medida: str            # "L" ou "kg"

    @property
    def total(self) -> float:
        return self.unidades * self.qtd_unidade

    def descricao(self) -> str:
        q = f"{self.qtd_unidade:g}".replace(".", ",")
        if self.medida == "un":
            return f"{self.unidades} un"
        return f"{self.unidades} x {q} {self.medida}" if self.unidades > 1 else f"{q} {self.medida}"


_FATOR = {"ml": (0.001, "L"), "cl": (0.01, "L"), "l": (1, "L"), "lt": (1, "L"), "lts": (1, "L"),
          "g": (0.001, "kg"), "gr": (0.001, "kg"), "kg": (1, "kg")}
_RE_QTD = re.compile(r"(?:(\d+)\s*x\s*)?(\d+(?:[.,]\d+)?)\s*(ml|cl|lts|lt|l|kg|gr|g)\b", re.I)
_RE_PACK_NOME = re.compile(r"\b(?:pack|emb\.?)\s*(\d+)\b|\b(\d+)\s*(?:x|un\b|unid)", re.I)


def ler_embalagem(*textos: str, contar_unidades: bool = False) -> Embalagem | None:
    """Tenta cada texto por ordem (embalagem do site primeiro, depois o nome).
    Com contar_unidades=True (ovos), le "12 un" / "emb. 6 Un" como numero de unidades."""
    if contar_unidades:
        for texto in textos:
            m = re.search(r"(\d+)\s*(?:un\b|unid|ovos)", texto or "", re.I)
            if m and int(m.group(1)) > 0:
                return Embalagem(int(m.group(1)), 1.0, "un")
        return None
    for texto in textos:
        if not texto:
            continue
        m = _RE_QTD.search(texto.replace(",", "."))
        if not m:
            continue
        unidades = int(m.group(1)) if m.group(1) else 1
        fator, medida = _FATOR[m.group(3).lower()]
        qtd = float(m.group(2)) * fator
        if unidades == 1:  # "460 gr (4 un)" ou "Pack 6" no nome
            extra = re.search(r"\((\d+)\s*un", texto, re.I)
            if extra:
                unidades = int(extra.group(1))
                qtd = qtd / unidades
        return Embalagem(unidades, round(qtd, 4), medida)
    return None


def unidades_no_nome(nome: str) -> int | None:
    m = _RE_PACK_NOME.search(nome or "")
    if m:
        n = int(m.group(1) or m.group(2))
        return n if 1 < n <= 48 else None
    return None


# ---------------------------------------------------------------- itens

@dataclass
class RegraItem:
    nome: str
    palavras_url: list[list[str]]      # para descobrir candidatos no sitemap (qualquer grupo serve)
    obrigatorio: list[list[str]]       # no nome/categoria: todos os termos de pelo menos um grupo
    exclui: list[str]                  # termos que tiram o produto (sem lactose, vegetal...)
    medida: str                        # "L" ou "kg"
    tamanhos_unidade: tuple[float, float] | None = None   # (min, max) por unidade; fora = excluido
    nota: str = ""                     # aviso mostrado por baixo do titulo
    pack_unidade: tuple[float, float] | None = None  # tamanho (min, max) de cada unidade num pack; o numero de unidades e livre
    confirma_categoria: tuple[str, ...] = ()  # termos que, na categoria do site, confirmam o produto
    nome_comeca: tuple[str, ...] = ()         # se preenchido, o nome tem de comecar por um destes termos
    agrupar_por_tamanho: bool = False  # ovos: seccoes por tamanho (XL, L, M...) em vez de individual/pack


ITENS = {
    "leite meio-gordo": RegraItem(
        nome="Leite meio-gordo",
        palavras_url=[["leite", "meio", "gordo"]],
        obrigatorio=[["leite", "meio gordo"]],
        exclui=["lactose", "achocolat", "chocolate", "cacau", "soja", "aveia", "amendoa", "arroz", "coco",
                "vegetal", "condensado", " po ", "evaporado", "proteina", "fermentado", "kefir", "cafe",
                "morango", "baunilha", "infantil", "crescimento", "cabra", "ovelha", "livre"],
        medida="L",
        tamanhos_unidade=(1.0, 1.0),   # so 1 L; mini-pacotes e garrafoes contam como tamanho fora do comum
        pack_unidade=(1.0, 1.0),
        confirma_categoria=("meio gordo",),
    ),
    "achocolatado": RegraItem(
        nome="Achocolatado (bebida pronta: caixinhas e garrafas)",
        palavras_url=[["achocolatado"], ["leite", "chocolate"], ["bebida", "chocolate"]],
        obrigatorio=[["achocolatad"], ["leite", "chocolate"], ["bebida", "chocolate"]],
        exclui=[" po ", "soluvel", "cereais", "bolacha", "biscoito", "barra", "gelado", "iogurte",
                "sobremesa", "pudim", "tablete", "creme", "bombom", "cacau magro", "capsula", "bolito", "bolo",
                "vegetal", "soja", "aveia", "amendoa", "arroz", "coco", "proteina", "protein", "lactose"],
        medida="L",
        pack_unidade=(0.15, 1.0),  # caixinhas ou garrafas de 1 L
        confirma_categoria=("achocolatad",),
    ),
    "achocolatado em po": RegraItem(
        nome="Achocolatado em pó",
        palavras_url=[["achocolatado", "po"], ["chocolate", "po"], ["cacau", "po"], ["nesquik"]],
        obrigatorio=[["achocolatad", " po "], ["chocolate", " po "], ["cacau", " po "]],
        exclui=["bolo", "sobremesa", "mousse", "cereais", "barra", "bolacha", "pronto", "uht", "bebida",
                "leite achocolatado", "capsula", "culinaria", "cacau", "panqueca", "proteina", "protein",
                "morango", "baunilha", "pepitas", "cobertura", "suplemento", "queijinho", "cafe"],
        confirma_categoria=("achocolatad", "chocolate em po"),
        medida="kg",
        nota="Por quilo, e por isso não comparável com a bebida pronta: com o pó ainda entra o leite.",
    ),
    "ovos": RegraItem(
        nome="Ovos",
        palavras_url=[["ovos"]],
        obrigatorio=[["ovos"], ["ovo "]],
        exclui=["chocolate", "pascoa", "trouxas", "doce", "codorniz", "liquido", "clara", "gema", "kinder",
                "moles", "massa", "surpresa", "pao", "bolo", "maionese", "cozidos", "cozido"],
        medida="un",
        agrupar_por_tamanho=True,
        nome_comeca=("ovos", "ovo "),
        confirma_categoria=("ovos",),
        nota="Comparados pelo preço por ovo, separados por tamanho. O tipo de criação não conta.",
    ),
    "ice tea": RegraItem(
        nome="Ice Tea em caixinha",
        palavras_url=[["ice", "tea"], ["iced", "tea"]],
        obrigatorio=[["ice tea"], ["iced tea"]],
        exclui=["lata", "po ", "capsula", "gelado"],
        medida="L",
        tamanhos_unidade=(0.15, 0.25),  # caixinhas de 200/250 ml; garrafas ficam de fora
        pack_unidade=(0.15, 0.25),
        confirma_categoria=("ice tea", "iced tea", "cha"),
    ),
}


@dataclass
class Classificacao:
    entra: bool
    certeza: str          # "alta" | "baixa"
    motivo: str = ""
    embalagem: Embalagem | None = None


def classificar(item: RegraItem, nome: str, categoria: str, embalagem_site: str) -> Classificacao:
    # o nome da insignia (marca propria) nao conta para as exclusoes: "Pingo Doce" nao e um doce
    so_nome = f" {norm(nome)} ".replace(" pingo doce ", " ").replace(" continente ", " ")

    # o nome tem de corresponder; a categoria so serve para confirmar
    # (ex.: "Cafe, Cha e Achocolatados" nao faz de um cafe um achocolatado)
    if not any(all(t in so_nome for t in grupo) for grupo in item.obrigatorio):
        return Classificacao(False, "alta", "nao corresponde ao item")
    if item.nome_comeca and not norm(nome).strip().startswith(item.nome_comeca):
        return Classificacao(False, "alta", "não é o produto em si (nome não começa por ovos)")
    for termo in item.exclui:
        if termo in so_nome:
            return Classificacao(False, "alta", f"excluido: '{termo.strip()}'")

    emb = ler_embalagem(embalagem_site, nome, contar_unidades=item.medida == "un")
    if emb is None:
        return Classificacao(False, "baixa", "embalagem não identificada (confirmar à mão)")
    if emb.medida != item.medida:
        return Classificacao(False, "baixa", f"medida em {emb.medida}, esperado {item.medida}")
    # "Pack 6" so no nome, com embalagem do site a dizer o volume de uma unidade
    if emb.unidades == 1:
        n = unidades_no_nome(nome)
        if n:
            # "Pack 8" no nome com "8 L" no site: o site deu o total, nao o volume de cada unidade
            texto_emb = (embalagem_site or "").lower()
            if "x" not in texto_emb.replace("ex", "") and emb.qtd_unidade / n >= 0.1:
                emb = Embalagem(n, round(emb.qtd_unidade / n, 4), emb.medida)
            else:
                emb = Embalagem(n, emb.qtd_unidade, emb.medida)

    # packs: qualquer numero de unidades serve; o preco por litro diz qual compensa
    if emb.unidades > 1 and item.pack_unidade:
        lo, hi = item.pack_unidade
        if not (lo - 1e-6 <= emb.qtd_unidade <= hi + 1e-6):
            return Classificacao(False, "alta", f"pack com unidades de outro tamanho ({emb.descricao()})", emb)

    if item.tamanhos_unidade:
        lo, hi = item.tamanhos_unidade
        if not (lo - 1e-6 <= emb.qtd_unidade <= hi + 1e-6):
            return Classificacao(False, "alta", f"tamanho fora do comum ({emb.descricao()})", emb)

    # Certeza baixa quando o site nao confirma pela categoria
    cat = norm(categoria)
    confirma = any(all(t in cat for t in grupo) for grupo in item.obrigatorio) or any(
        t in cat for t in item.confirma_categoria)
    return Classificacao(True, "alta" if confirma else "baixa",
                         "" if confirma else "categoria do site nao confirma", emb)


_TAM = {"extra grandes": "XL", "extra grande": "XL", "grandes": "L", "grande": "L",
        "medios": "M", "medio": "M", "pequenos": "S", "pequeno": "S"}
ORDEM_TAMANHOS = ["XL", "L", "M/L", "L/XL", "M", "S/M", "S", "tamanho não indicado"]


def tamanho_ovo(nome: str) -> str:
    m = re.search(r"(?<![A-Za-z])(XL|L|M|S)\s*/\s*(XL|L|M|S)(?![A-Za-z])", nome or "")
    if m:
        a, b = sorted([m.group(1), m.group(2)], key=lambda t: ["S", "M", "L", "XL"].index(t))
        return f"{a}/{b}"
    m = re.search(r"(?:classe|tamanho|tam\.?)\s*(XL|L|M|S)(?![A-Za-z])", nome or "", re.I)
    if m:
        return m.group(1).upper()
    m = re.search(r"(?<![A-Za-z])(XL|L|M|S)(?![A-Za-z/])", nome or "")
    if m:
        return m.group(1)
    n = norm(nome)
    for palavra, t in _TAM.items():
        if palavra in n:
            return t
    return "tamanho não indicado"
