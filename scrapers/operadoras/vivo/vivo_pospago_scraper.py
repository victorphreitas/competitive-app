"""
================================================================================
SCRAPER — Vivo Pós-pago nas 27 capitais (SOMENTE ofertas visíveis no frontend)
================================================================================

CONTEXTO / ENGENHARIA REVERSA (auditado em response.html BSB e Maceió):
- A página é AEM (Adobe). Os cards são renderizados direto no HTML como
  <div class="unique-card">. NÃO há JSON __NEXT_DATA__ (diferente da Claro).
- A cidade é definida por COOKIES (não vai na URL):
      vivo_reg_city   -> slug (ex.: 'maceio')
      vivo_reg_state  -> UF   (ex.: 'AL')
      regional        -> UF
      vivo_reg_ddd    -> DDD  (ex.: '82')
      vivo_pretty_city-> base64(urlencode(NomeBonito))  ex.: 'Maceió'

--------------------------------------------------------------------------------
POR QUE "22" QUANDO SÓ EXISTEM 11 OFERTAS  (o bug que estamos evitando):
- Cada card real contém 2 elementos ".unique-card__white-box":
      #1 = o card de verdade (plano, preço, benefícios)
      #2 = a caixa "Mais informações" (SEM plano/preço)
  => 11 cards reais x 2 white-box = 22. Iterar white-box conta em DOBRO.
- Há ainda ~3 ".card-unique-renderer" VAZIOS (slots do Adobe Target), sem plano.
- O carrossel "glider" pode repetir visualmente o 1º card.

TRÊS TRAVAS DE SEGURANÇA (garantem só o que aparece no frontend):
  (1) Iterar em  div.unique-card   (1 por card, nunca white-box).
  (2) Exigir  .unique-card__plan  E  .total-card-price-value  preenchidos
      (descarta placeholders do Target e a caixa "Mais informações").
  (3) Deduplicar por chave (offer_code) ou, na falta dele (planos Família via
      modal), por (plano + gb + preço). Elimina repetição do carrossel.

SAÍDAS: vivo_pospago_<DATA>.json  e  vivo_pospago_<DATA>.csv
        (salvos incrementalmente = checkpoint por cidade)
        <DATA> = data de extração no formato AAAA-MM-DD.
        A data de extração também é gravada em cada registro (coluna
        'data_extracao').

Rode com:  python scraper_vivo_pos_capitais.py
================================================================================
"""

import re
import csv
import json
import time
import base64
import unicodedata
import urllib.parse
from pathlib import Path
from datetime import datetime

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
URL = "https://vivo.com.br/para-voce/produtos-e-servicos/para-o-celular/planos-pos-pago"
BASE_DIR = Path(__file__).parent

# Data de extração (capturada uma vez no início da execução).
# Usada tanto no NOME dos arquivos quanto DENTRO de cada registro.
DATA_EXTRACAO = datetime.now().strftime("%Y-%m-%d")

# Segmento fixo deste scraper (gravado em cada registro no JSON e no CSV).
SEGMENTO = "pos-pago"

# Operadora fixa deste scraper (gravada em cada registro no JSON e no CSV).
OPERADORA = "vivo"

OUTPUT_DIR = BASE_DIR / "output"
OUT_JSON = OUTPUT_DIR / f"vivo_pospago_{DATA_EXTRACAO}.json"
OUT_CSV = OUTPUT_DIR / f"vivo_pospago_{DATA_EXTRACAO}.csv"

DELAY_ENTRE_CIDADES = 2.0   # segundos (educado com o servidor)
MAX_TENTATIVAS = 3
TIMEOUT = 30

# ---------------------------------------------------------------------------
# 27 CAPITAIS  (nome_bonito, uf, ddd, slug)
# slug = vivo_reg_city. O scraper VALIDA a cidade retornada; se alguma capital
# falhar na validação, ajuste apenas o campo 'slug' dela abaixo.
# ---------------------------------------------------------------------------
CAPITAIS = [
    {"nome": "Rio Branco",     "uf": "AC", "ddd": "68", "slug": "rio_branco"},
    {"nome": "Maceió",         "uf": "AL", "ddd": "82", "slug": "maceio"},
    {"nome": "Macapá",         "uf": "AP", "ddd": "96", "slug": "macapa"},
    {"nome": "Manaus",         "uf": "AM", "ddd": "92", "slug": "manaus"},
    {"nome": "Salvador",       "uf": "BA", "ddd": "71", "slug": "salvador"},
    {"nome": "Fortaleza",      "uf": "CE", "ddd": "85", "slug": "fortaleza"},
    {"nome": "Brasília",       "uf": "DF", "ddd": "61", "slug": "brasilia"},
    {"nome": "Vitória",        "uf": "ES", "ddd": "27", "slug": "vitoria"},
    {"nome": "Goiânia",        "uf": "GO", "ddd": "62", "slug": "goiania"},
    {"nome": "São Luís",       "uf": "MA", "ddd": "98", "slug": "sao_luis"},
    {"nome": "Cuiabá",         "uf": "MT", "ddd": "65", "slug": "cuiaba"},
    {"nome": "Campo Grande",   "uf": "MS", "ddd": "67", "slug": "campo_grande"},
    {"nome": "Belo Horizonte", "uf": "MG", "ddd": "31", "slug": "belo_horizonte"},
    {"nome": "Belém",          "uf": "PA", "ddd": "91", "slug": "belem"},
    {"nome": "João Pessoa",    "uf": "PB", "ddd": "83", "slug": "joao_pessoa"},
    {"nome": "Curitiba",       "uf": "PR", "ddd": "41", "slug": "curitiba"},
    {"nome": "Recife",         "uf": "PE", "ddd": "81", "slug": "recife"},
    {"nome": "Teresina",       "uf": "PI", "ddd": "86", "slug": "teresina"},
    {"nome": "Rio de Janeiro", "uf": "RJ", "ddd": "21", "slug": "rio_de_janeiro"},
    {"nome": "Natal",          "uf": "RN", "ddd": "84", "slug": "natal"},
    {"nome": "Porto Alegre",   "uf": "RS", "ddd": "51", "slug": "porto_alegre"},
    {"nome": "Porto Velho",    "uf": "RO", "ddd": "69", "slug": "porto_velho"},
    {"nome": "Boa Vista",      "uf": "RR", "ddd": "95", "slug": "boa_vista"},
    {"nome": "Florianópolis",  "uf": "SC", "ddd": "48", "slug": "florianopolis"},
    {"nome": "São Paulo",      "uf": "SP", "ddd": "11", "slug": "sao_paulo"},
    {"nome": "Aracaju",        "uf": "SE", "ddd": "79", "slug": "aracaju"},
    {"nome": "Palmas",         "uf": "TO", "ddd": "63", "slug": "palmas"},
]

# ---------------------------------------------------------------------------
# COOKIES / HEADERS BASE (do request que retorna 200)
# Os campos de cidade são sobrescritos por cidade em build_cookies().
# ---------------------------------------------------------------------------
BASE_COOKIES = {
    '_gcl_au': '1.1.195293213.1785935636',
    '_ga': 'GA1.1.23891834.1785935636',
    '_fbp': 'fb.2.1785935636702.721748133255343789',
    '_cs_c': '0',
    '_tt_enable_cookie': '1',
    '_ttp': '01KZ90YE7MZTFMW1GW4KFRWMB6_.tt.2',
    'movel_ctrl_abandon_cart': 'controle',
    'kndctr_F93F88C35ABCCD070A495CF8_AdobeOrg_identity':
        'CiY2MDI1MzY1MDM0OTE2MDExODUxMjgzOTU2NTkyNDEwNTQ3MDMxOVIQCPjTvJD9MxgBKgNWQTYwA_AB_tvZlP8z',
    'AMCV_F93F88C35ABCCD070A495CF8%40AdobeOrg':
        '179643557%7CMCIDTS%7C20678%7CMCMID%7C60253650349160118512839565924105470319%7CvVersion%7C5.5.0',
    'affinity': '"988b8f12cba5b949"',
    'ck_cs': 'false',
    'mboxEdgeCluster': '34',
    'kndctr_F93F88C35ABCCD070A495CF8_AdobeOrg_cluster': 'va6',
}

HEADERS = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
    'Accept-Language': 'en-US,en;q=0.9',
    'Connection': 'keep-alive',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
    'Upgrade-Insecure-Requests': '1',
    'User-Agent': 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Mobile Safari/537.36',
    'sec-ch-ua': '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
    'sec-ch-ua-mobile': '?1',
    'sec-ch-ua-platform': '"Android"',
}


# ---------------------------------------------------------------------------
# COOKIES por cidade
# ---------------------------------------------------------------------------
def pretty_city_cookie(nome: str) -> str:
    """Reproduz vivo_pretty_city = base64(urlencode(NomeBonito))."""
    return base64.b64encode(urllib.parse.quote(nome).encode()).decode()


def build_cookies(cidade: dict) -> dict:
    c = dict(BASE_COOKIES)
    c["vivo_reg_city"] = cidade["slug"]
    c["vivo_reg_state"] = cidade["uf"]
    c["regional"] = cidade["uf"]
    c["vivo_reg_ddd"] = cidade["ddd"]
    c["vivo_pretty_city"] = pretty_city_cookie(cidade["nome"])
    return c


# ---------------------------------------------------------------------------
# PARSER
# ---------------------------------------------------------------------------
def _txt(el):
    return el.get_text(" ", strip=True) if el else ""


def _offer_code(href: str) -> str:
    m = re.search(r"[?&]offer=([A-Z0-9]+)", href or "")
    return m.group(1) if m else ""


def parse_card(card) -> dict:
    label = _txt(card.select_one(".unique-card__label")).replace("Oferta Recomendada", "").strip()
    plano = _txt(card.select_one(".unique-card__plan"))
    gb_total = _txt(card.select_one(".unique-card__header-benefit-text-big"))
    composicao = [_txt(x) for x in card.select(".unique-card__switch-bonus-text") if _txt(x)]

    apps_cobranded = []
    for item in card.select(".unique-card__features-cobranded-item"):
        titulo = _txt(item.select_one(".unique-card__features-cobranded-title"))
        img = item.select_one("img")
        if titulo or (img and img.get("alt")):
            apps_cobranded.append({
                "descricao": titulo,
                "img_alt": (img.get("alt", "").strip() if img else ""),
                "img_src": (img.get("src", "").strip() if img else ""),
            })

    beneficios = []
    for item in card.select(".unique-card__features-item"):
        titulo = _txt(item.select_one(".unique-card__features-title"))
        completo = _txt(item)
        desc = completo
        if titulo and completo.startswith(titulo):
            desc = completo[len(titulo):].strip(" :-")
        beneficios.append({"titulo": titulo, "descricao": desc})

    # Preço real: .total-card-price-value (ignora placeholder {{ total }})
    preco_txt = _txt(card.select_one(".total-card-price-value"))
    preco_valor = None
    if preco_txt:
        m = re.search(r"(\d+)(?:,(\d{2}))?", preco_txt)
        if m:
            preco_valor = float(f"{m.group(1)}.{m.group(2) or '00'}")
    periodo = _txt(card.select_one(".unique-card__price-new--side")) or "/mês"

    # Link de contratação (planos "Pós" têm checkout; "Família" abrem modal)
    url_contratar = ""
    for a in card.select("a"):
        if "contratar" in _txt(a).lower() or "checkout" in (a.get("href") or "").lower():
            url_contratar = a.get("href", "")
            break

    doc = card.select_one("a[href^=VIV]")

    return {
        "label": label,
        "plano": plano,
        "gb_total": gb_total,
        "composicao": composicao,
        "apps_cobranded": apps_cobranded,
        "beneficios": beneficios,
        "preco_mensal": preco_txt,
        "preco_valor": preco_valor,
        "periodo": periodo,
        "offer_code": _offer_code(url_contratar),
        "url_contratar": url_contratar,
        "doc_oferta": (doc.get("href", "") if doc else ""),
    }


def cidade_retornada(soup) -> str:
    """Lê 'Ofertas para <span class=black>Cidade (UF)</span>' para validação."""
    sp = soup.find("span", class_="black")
    return _txt(sp)


def _dedupe_key(card: dict) -> str:
    """Chave de deduplicação: offer_code quando existe; senão plano+gb+preço."""
    if card["offer_code"]:
        return f"offer::{card['offer_code']}"
    return f"plan::{card['plano']}|{card['gb_total']}|{card['preco_mensal']}"


def parse_html(html: str):
    """
    Retorna (lista_de_cards_visiveis, cidade_validada).

    Aplica as 3 travas:
      (1) itera div.unique-card
      (2) exige plano E preço preenchidos
      (3) deduplica por offer_code (ou plano+gb+preço)
    """
    soup = BeautifulSoup(html, "html.parser")
    vistos = set()
    resultados = []

    for c in soup.select("div.unique-card"):          # trava (1)
        plano = _txt(c.select_one(".unique-card__plan"))
        preco = _txt(c.select_one(".total-card-price-value"))
        if not plano or not preco:                    # trava (2)
            continue
        card = parse_card(c)
        chave = _dedupe_key(card)
        if chave in vistos:                           # trava (3)
            continue
        vistos.add(chave)
        resultados.append(card)

    return resultados, cidade_retornada(soup)


# ---------------------------------------------------------------------------
# REDE (com retry + backoff)
# ---------------------------------------------------------------------------
def fetch(cidade: dict) -> str:
    cookies = build_cookies(cidade)
    ultimo_erro = None
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        try:
            r = requests.get(URL, cookies=cookies, headers=HEADERS, timeout=TIMEOUT)
            if r.status_code == 200:
                r.encoding = r.apparent_encoding or "utf-8"
                return r.text
            ultimo_erro = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            ultimo_erro = f"{type(e).__name__}: {e}"
        espera = 2 ** tentativa
        print(f"    tentativa {tentativa} falhou ({ultimo_erro}); aguardando {espera}s...")
        time.sleep(espera)
    raise RuntimeError(f"Falha após {MAX_TENTATIVAS} tentativas: {ultimo_erro}")


# ---------------------------------------------------------------------------
# SAÍDAS (incrementais / checkpoint)
# ---------------------------------------------------------------------------
def salvar_json(registros: list):
    OUT_JSON.write_text(json.dumps(registros, ensure_ascii=False, indent=2), encoding="utf-8")


def _beneficios_txt(bs):
    partes = []
    for b in bs:
        titulo = (b.get("titulo") or "").rstrip(": ").strip()
        desc = (b.get("descricao") or "").strip()
        if titulo and desc:
            partes.append(f"{titulo}: {desc}")
        elif titulo or desc:
            partes.append(titulo or desc)
    return " || ".join(partes)


def _apps_txt(apps):
    return " || ".join(a["descricao"] for a in apps if a["descricao"])


def salvar_csv(registros: list):
    campos = ["data_extracao", "operadora", "segmento", "cidade", "uf", "ddd", "cidade_validada", "label", "plano",
              "gb_total", "composicao", "preco_mensal", "preco_valor", "periodo",
              "apps_cobranded", "beneficios", "offer_code", "url_contratar", "doc_oferta"]
    with OUT_CSV.open("w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig p/ Excel PT-BR
        w = csv.writer(f, delimiter=";")
        w.writerow(campos)
        for r in registros:
            w.writerow([
                r["data_extracao"], r["operadora"], r["segmento"],
                r["cidade"], r["uf"], r["ddd"], r["cidade_validada"],
                r["label"], r["plano"], r["gb_total"],
                " + ".join(r["composicao"]),
                r["preco_mensal"],
                (str(r["preco_valor"]).replace(".", ",") if r["preco_valor"] is not None else ""),
                r["periodo"],
                _apps_txt(r["apps_cobranded"]),
                _beneficios_txt(r["beneficios"]),
                r["offer_code"], r["url_contratar"], r["doc_oferta"],
            ])


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s)


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------
def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    todos = []
    resumo = []
    for i, cidade in enumerate(CAPITAIS, 1):
        print(f"[{i:2}/27] {cidade['nome']} ({cidade['uf']}) ...")
        try:
            html = fetch(cidade)
            cards, cidade_val = parse_html(html)

            # validação: a cidade retornada bate com a solicitada?
            ok = _norm(cidade["nome"]) in _norm(cidade_val)
            if not ok:
                print(f"    [AVISO] VALIDAÇÃO: pedi '{cidade['nome']}' mas a página diz "
                      f"'{cidade_val}'. Ajuste o slug desta capital. (dados NÃO salvos)")
                resumo.append((cidade["nome"], cidade["uf"], 0, f"cidade errada: {cidade_val}"))
                time.sleep(DELAY_ENTRE_CIDADES)
                continue

            for c in cards:
                todos.append({
                    "data_extracao": DATA_EXTRACAO,
                    "operadora": OPERADORA,
                    "segmento": SEGMENTO,
                    "cidade": cidade["nome"], "uf": cidade["uf"], "ddd": cidade["ddd"],
                    "cidade_validada": cidade_val, **c,
                })

            # checkpoint: salva a cada cidade
            salvar_json(todos)
            salvar_csv(todos)
            print(f"    [OK] {len(cards)} ofertas visíveis | validada: {cidade_val}")
            resumo.append((cidade["nome"], cidade["uf"], len(cards), "ok"))

        except Exception as e:
            print(f"    [ERRO] {e}")
            resumo.append((cidade["nome"], cidade["uf"], 0, f"erro: {e}"))

        time.sleep(DELAY_ENTRE_CIDADES)

    # relatório final
    print("\n" + "=" * 62)
    print("RESUMO FINAL")
    print("=" * 62)
    total_ok = sum(1 for *_, s in resumo if s == "ok")
    for nome, uf, n, status in resumo:
        print(f"  {nome:16} ({uf}) -> {n:2} ofertas | {status}")
    print(f"\nCapitais OK: {total_ok}/27 | Total de ofertas: {len(todos)}")
    print(f"Data de extração: {DATA_EXTRACAO}")
    print(f"JSON: {OUT_JSON.resolve()}")
    print(f"CSV : {OUT_CSV.resolve()}")


if __name__ == "__main__":
    main()
