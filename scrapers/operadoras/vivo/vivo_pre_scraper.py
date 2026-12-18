#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vivo_pre_scraper.py
===================
Scraper das ofertas do Vivo Pre-Pago (vivo.com.br) para as 27 capitais do Brasil.

ENGENHARIA REVERSA (primeiros principios)
-----------------------------------------
1) A pagina /para-voce/produtos-e-servicos/para-o-celular/pre-pago/vivo-pre e
   renderizada SERVER-SIDE (Adobe AEM). Nao ha XHR/JSON de ofertas: os cards ja
   vem no HTML da resposta do GET.
2) A regionalizacao NAO vem de querystring nem de payload. Ela vem de COOKIES
   lidos pelo servidor antes de renderizar:
        vivo_reg_city   -> slug da cidade  (ex.: rio_de_janeiro)
        vivo_reg_state  -> UF              (ex.: RJ)
        regional        -> UF              (ex.: RJ)
        vivo_reg_ddd    -> DDD             (ex.: 21)
        vivo_pretty_city-> base64(urlencode(nome)) (ex.: "Rio+de+Janeiro" -> UmlvK2RlK0phbmVpcm8=)
3) PROVA IRREFUTAVEL de que o cookie foi aceito: o HTML devolve no header
   <span class="black">Rio de Janeiro (RJ)</span>. Esse campo e capturado em
   "cidade_renderizada_no_site" e comparado com a cidade solicitada
   (flag "regionalizacao_confirmada"). Sem essa checagem estariamos ASSUMINDO
   que a regionalizacao funcionou; com ela, VERIFICAMOS.
4) Todos os demais cookies da requisicao original (_ga, _fbp, mbox, __cf_bm,
   affinity, etc.) sao de analytics/sessao e NAO sao necessarios. O __cf_bm
   (Cloudflare) e, inclusive, de curta duracao e reproduzi-lo estaticamente
   atrapalha. Por isso usamos sessao limpa por cidade.

SAIDAS
------
    output/vivo_pre_{YYYY-MM-DD}.json       -> dados das ofertas (card inteiro)
    logs/vivo_pre_logs_{YYYY-MM-DD}.json    -> erros / avisos / metricas

USO
---
    python vivo_pre_scraper.py                 # 27 capitais
    python vivo_pre_scraper.py --cidades RJ SP # apenas UFs escolhidas
    python vivo_pre_scraper.py --html-local arquivo.html   # testa o parser offline
"""

import argparse
import base64
import json
import os
import random
import re
import sys
import time
import unicodedata
from datetime import datetime
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# CONFIGURACAO
# ---------------------------------------------------------------------------

URL = "https://www.vivo.com.br/para-voce/produtos-e-servicos/para-o-celular/pre-pago/vivo-pre"
REFERER = "https://www.vivo.com.br/para-voce/produtos-e-servicos/para-o-celular/pre-pago/"

OUTPUT_DIR = "output"
LOGS_DIR = "logs"

TIMEOUT = 40
MAX_TENTATIVAS = 3
PAUSA_MIN, PAUSA_MAX = 1.5, 3.5   # anti-bloqueio entre cidades

# 27 capitais (26 estados + DF). DDD = DDD da capital.
CAPITAIS = [
    {"cidade": "Rio Branco",      "uf": "AC", "ddd": "68"},
    {"cidade": "Maceió",          "uf": "AL", "ddd": "82"},
    {"cidade": "Macapá",          "uf": "AP", "ddd": "96"},
    {"cidade": "Manaus",          "uf": "AM", "ddd": "92"},
    {"cidade": "Salvador",        "uf": "BA", "ddd": "71"},
    {"cidade": "Fortaleza",       "uf": "CE", "ddd": "85"},
    {"cidade": "Brasília",        "uf": "DF", "ddd": "61"},
    {"cidade": "Vitória",         "uf": "ES", "ddd": "27"},
    {"cidade": "Goiânia",         "uf": "GO", "ddd": "62"},
    {"cidade": "São Luís",        "uf": "MA", "ddd": "98"},
    {"cidade": "Cuiabá",          "uf": "MT", "ddd": "65"},
    {"cidade": "Campo Grande",    "uf": "MS", "ddd": "67"},
    {"cidade": "Belo Horizonte",  "uf": "MG", "ddd": "31"},
    {"cidade": "Belém",           "uf": "PA", "ddd": "91"},
    {"cidade": "João Pessoa",     "uf": "PB", "ddd": "83"},
    {"cidade": "Curitiba",        "uf": "PR", "ddd": "41"},
    {"cidade": "Recife",          "uf": "PE", "ddd": "81"},
    {"cidade": "Teresina",        "uf": "PI", "ddd": "86"},
    {"cidade": "Rio de Janeiro",  "uf": "RJ", "ddd": "21"},
    {"cidade": "Natal",           "uf": "RN", "ddd": "84"},
    {"cidade": "Porto Alegre",    "uf": "RS", "ddd": "51"},
    {"cidade": "Porto Velho",     "uf": "RO", "ddd": "69"},
    {"cidade": "Boa Vista",       "uf": "RR", "ddd": "95"},
    {"cidade": "Florianópolis",   "uf": "SC", "ddd": "48"},
    {"cidade": "São Paulo",       "uf": "SP", "ddd": "11"},
    {"cidade": "Aracaju",         "uf": "SE", "ddd": "79"},
    {"cidade": "Palmas",          "uf": "TO", "ddd": "63"},
]

HEADERS = {
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
               "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Connection": "keep-alive",
    "Referer": REFERER,
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"),
    "sec-ch-ua": '"Not=A?Brand";v="99", "Google Chrome";v="140", "Chromium";v="140"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def normalizar_slug(nome: str) -> str:
    """'São Paulo' -> 'sao_paulo'  (sem acento, minusculo, underscore)."""
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^\w\s-]", "", s).strip().lower()
    return re.sub(r"[\s-]+", "_", s)


def pretty_city_b64(nome: str) -> str:
    """'Rio de Janeiro' -> base64('Rio+de+Janeiro') = 'UmlvK2RlK0phbmVpcm8='."""
    return base64.b64encode(quote_plus(nome).encode("utf-8")).decode("ascii")


def limpo(txt) -> str:
    if txt is None:
        return ""
    if hasattr(txt, "get_text"):
        txt = txt.get_text(" ", strip=True)
    txt = txt.replace("\xa0", " ")
    return re.sub(r"\s+", " ", txt).strip()


def to_float(valor: str):
    """'1.234,56' / '30' -> float. Retorna None se nao numerico."""
    if not valor:
        return None
    v = re.sub(r"[^\d,.-]", "", valor).replace(".", "").replace(",", ".")
    try:
        return float(v)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# PARSER DOS CARDS
# ---------------------------------------------------------------------------

def parse_card(card, posicao: int) -> dict:
    """Extrai o CARD INTEIRO (visivel + 'Mais detalhes' colapsado)."""

    # --- Tag / selo (ex.: "Melhor Oferta", "Só R$ 1 por dia!") ---------------
    tag, tag_cor = "", ""
    el_tag = card.select_one(".unique-card__label")
    if el_tag:
        clone = BeautifulSoup(str(el_tag), "html.parser")
        for sr in clone.select(".sr-only"):   # remove texto de acessibilidade
            sr.decompose()
        tag = limpo(clone)
        m = re.search(r"background-color:\s*([^;\"]+)", el_tag.get("style", "") or "")
        tag_cor = m.group(1).strip() if m else ""

    # --- Nome do plano e franquia principal ---------------------------------
    plano = limpo(card.select_one(".unique-card__plan"))
    franquia = limpo(card.select_one(".unique-card__header-benefit-text-big"))
    franquia_gb = to_float(re.sub(r"(?i)\s*gb", "", franquia)) if franquia else None

    # --- Bullets com check (o que esta incluso) -----------------------------
    bullets = [limpo(li) for li in card.select(
        ".unique-card__switch-list li .unique-card__switch-bonus-text")]
    bullets = [b for b in bullets if b]

    # --- Subtitulo (ex.: bonus de portabilidade) ----------------------------
    subtitulo = limpo(card.select_one(".unique-card__subtitulo"))

    # --- Beneficio co-branded (ex.: Vale Saúde Farma) -----------------------
    cobranded = []
    for c in card.select(".unique-card__features-cobranded-item"):
        cobranded.append({
            "titulo": limpo(c.select_one(".unique-card__features-cobranded-title")),
            "logo": (c.select_one(".unique-card__features-cobranded-icons--logo img") or {}).get("src", "")
                    if c.select_one(".unique-card__features-cobranded-icons--logo img") else "",
        })
    cobranded = [c for c in cobranded if c["titulo"]]

    # --- Preco ---------------------------------------------------------------
    el_preco = card.select_one("[data-original-price]")
    preco_raw = el_preco.get("data-original-price") if el_preco else ""
    preco = to_float(preco_raw)
    preco_prefixo = limpo(card.select_one(".unique-card__price-new-combo"))   # "Nas recargas de"
    # o bloco de preco carrega placeholders Vue ("{{ total }}") e texto de
    # leitor de tela ("Valor") -> removidos para nao poluir o dado
    preco_texto = limpo(card.select_one(".unique-card__price-new"))
    preco_texto = re.sub(r"\{\{.*?\}\}", "", preco_texto)
    preco_texto = re.sub(r"^\s*Valor\s*", "", preco_texto)
    preco_texto = limpo(preco_texto)
    validade = limpo(card.select_one(".unique-card__price-description"))       # "Por 30 dias"
    validade_dias = None
    m = re.search(r"(\d+)\s*dia", validade, re.I) if validade else None
    if m:
        validade_dias = int(m.group(1))
    preco_antigo = limpo(card.select_one(".unique-card__price-old"))

    # --- Detalhes (dentro do <details> "Mais detalhes") ---------------------
    detalhes = []
    for item in card.select(".unique-card__gray-box .unique-card__features-item"):
        detalhes.append({
            "titulo": limpo(item.select_one(".unique-card__features-title")),
            "descricao": limpo(item.select_one(".unique-card__features-description")),
        })
    detalhes = [d for d in detalhes if d["titulo"] or d["descricao"]]

    # --- Apps / servicos digitais inclusos ----------------------------------
    apps = []
    for ic in card.select(".unique-card__features-icons__icon"):
        nome = (ic.get("data-name") or "").strip()
        img = ic.select_one("img")
        alt = limpo(img.get("alt")) if img else ""
        bruto = nome or alt
        if bruto:
            # data-name vem como "Logo Skeelo", "Logo Hube Jornais" etc.
            apps.append(limpo(re.sub(r"(?i)^\s*(logo|ícone|icone)\s+(do\s+app\s+)?", "", bruto)))
    apps = list(dict.fromkeys([a for a in apps if a]))

    # --- Codigo regulatorio da oferta (RGC) e links -------------------------
    el_rgc = card.select_one("[data-code-rgc]")
    codigo_oferta = el_rgc.get("data-code-rgc").strip() if el_rgc else ""

    links = []
    for a in card.select("a"):
        texto = limpo(a)
        href = (a.get("href") or "").strip()
        if texto:
            links.append({"texto": texto, "href": href})

    return {
        "posicao": posicao,
        "tag": tag,
        "tag_cor": tag_cor,
        "plano": plano,
        "franquia": franquia,
        "franquia_gb": franquia_gb,
        "beneficios": bullets,
        "subtitulo": subtitulo,
        "beneficios_cobranded": cobranded,
        "preco_prefixo": preco_prefixo,
        "preco_reais": preco,
        "preco_texto": preco_texto,
        "preco_antigo": preco_antigo,
        "validade_texto": validade,
        "validade_dias": validade_dias,
        "detalhes": detalhes,
        "apps_inclusos": apps,
        "codigo_oferta_rgc": codigo_oferta,
        "links": links,
    }


def parse_pagina(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    # Cidade que o SERVIDOR renderizou -> prova de que o cookie foi aceito
    cidade_site = ""
    for sp in soup.select(".new-compass-container p .black"):
        if limpo(sp):
            cidade_site = limpo(sp)
            break

    titulo_secao = ""
    subtitulo_secao = ""
    for h2 in soup.select("h2.h2"):
        if "vivo pré" in limpo(h2).lower() and "farm" in limpo(h2).lower():
            titulo_secao = limpo(h2)
            p = h2.find_next("p", class_="body")
            subtitulo_secao = limpo(p) if p else ""
            break

    cards = soup.select(".card-unique-renderer .unique-card")
    if not cards:                     # fallback defensivo
        cards = soup.select(".unique-card")

    ofertas = [parse_card(c, i + 1) for i, c in enumerate(cards)]

    # Tabela de renovacao por valor de recarga (modal "Mais informações")
    tabela_renovacao = []
    for tb in soup.select(".table__datatable table"):
        linhas = tb.select("tr")
        if not linhas:
            continue
        cabec = [limpo(td) for td in linhas[0].select("td, th")]
        if not cabec or "preço" not in " ".join(cabec).lower():
            continue
        for tr in linhas[1:]:
            celulas = [limpo(td) for td in tr.select("td")]
            if len(celulas) >= 4 and celulas[0]:
                tabela_renovacao.append({
                    "preco": celulas[0], "dias": celulas[1],
                    "franquia": celulas[2], "bonus": celulas[3],
                })
        if tabela_renovacao:
            break

    return {
        "cidade_renderizada_no_site": cidade_site,
        "titulo_secao": titulo_secao,
        "subtitulo_secao": subtitulo_secao,
        "qtd_ofertas": len(ofertas),
        "ofertas": ofertas,
        "tabela_renovacao_por_recarga": tabela_renovacao,
        "titulo_pagina": limpo(soup.title),
    }


# ---------------------------------------------------------------------------
# COLETA
# ---------------------------------------------------------------------------

def montar_cookies(cidade: str, uf: str, ddd: str) -> dict:
    return {
        "vivo_pretty_city": pretty_city_b64(cidade),
        "vivo_reg_city": normalizar_slug(cidade),
        "vivo_reg_state": uf,
        "regional": uf,
        "vivo_reg_ddd": ddd,
    }


def coletar_cidade(alvo: dict, logger: list) -> dict:
    cidade, uf, ddd = alvo["cidade"], alvo["uf"], alvo["ddd"]
    slug = normalizar_slug(cidade)
    cookies = montar_cookies(cidade, uf, ddd)

    ultimo_erro = None
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        try:
            with requests.Session() as s:     # sessao limpa: sem cookie de bot expirado
                s.headers.update(HEADERS)
                r = s.get(URL, cookies=cookies, timeout=TIMEOUT, allow_redirects=True)

            if r.status_code != 200:
                ultimo_erro = f"HTTP {r.status_code}"
                raise requests.HTTPError(ultimo_erro)

            dados = parse_pagina(r.text)

            if dados["qtd_ofertas"] == 0:
                ultimo_erro = "Nenhum card de oferta encontrado no HTML"
                raise ValueError(ultimo_erro)

            # Verificacao da regionalizacao (nao assumir: conferir)
            eco = dados["cidade_renderizada_no_site"]
            confirmada = bool(eco) and normalizar_slug(
                re.sub(r"\s*\(.*?\)\s*", "", eco)) == slug
            if not confirmada:
                logger.append({
                    "nivel": "AVISO",
                    "cidade": cidade, "uf": uf, "ddd": ddd,
                    "mensagem": ("Cidade renderizada pelo site difere da solicitada "
                                 f"(site='{eco}', solicitada='{cidade}'). "
                                 "Dados coletados mesmo assim."),
                    "timestamp": datetime.now().isoformat(timespec="seconds"),
                })

            return {
                "cidade": cidade,
                "cidade_slug": slug,
                "uf": uf,
                "ddd": ddd,
                "url": URL,
                "status_http": r.status_code,
                "regionalizacao_confirmada": confirmada,
                "coletado_em": datetime.now().isoformat(timespec="seconds"),
                **dados,
            }

        except Exception as e:
            ultimo_erro = f"{type(e).__name__}: {e}"
            if tentativa < MAX_TENTATIVAS:
                time.sleep(2 * tentativa)

    logger.append({
        "nivel": "ERRO",
        "cidade": cidade, "uf": uf, "ddd": ddd,
        "mensagem": f"Falha após {MAX_TENTATIVAS} tentativas. {ultimo_erro}",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    })
    return None


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Scraper Vivo Pré — 27 capitais")
    ap.add_argument("--cidades", nargs="*", default=None,
                    help="Filtra por UF (ex.: --cidades RJ SP MG)")
    ap.add_argument("--html-local", default=None,
                    help="Testa o parser em um HTML salvo, sem acessar a rede")
    args = ap.parse_args()

    data_ext = datetime.now().strftime("%Y-%m-%d")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)
    logger = []

    # ---- modo offline: valida o parser -----------------------------------
    if args.html_local:
        with open(args.html_local, encoding="utf-8") as f:
            dados = parse_pagina(f.read())
        print(json.dumps(dados, ensure_ascii=False, indent=2))
        return

    alvos = CAPITAIS
    if args.cidades:
        ufs = {u.upper() for u in args.cidades}
        alvos = [c for c in CAPITAIS if c["uf"] in ufs]

    resultados = []
    inicio = time.time()
    print(f"[{datetime.now():%H:%M:%S}] Iniciando coleta — {len(alvos)} cidade(s)\n")

    for i, alvo in enumerate(alvos, 1):
        print(f"  ({i:02d}/{len(alvos)}) {alvo['cidade']}/{alvo['uf']} (DDD {alvo['ddd']})...",
              end=" ", flush=True)
        r = coletar_cidade(alvo, logger)
        if r:
            resultados.append(r)
            flag = "OK" if r["regionalizacao_confirmada"] else "OK*"
            print(f"{flag} — {r['qtd_ofertas']} oferta(s) | site='{r['cidade_renderizada_no_site']}'")
        else:
            print("FALHOU")
        if i < len(alvos):
            time.sleep(random.uniform(PAUSA_MIN, PAUSA_MAX))

    duracao = round(time.time() - inicio, 1)

    saida = {
        "metadados": {
            "operadora": "Vivo",
            "produto": "Vivo Pré (Pré-Pago)",
            "url_origem": URL,
            "data_extracao": data_ext,
            "extraido_em": datetime.now().isoformat(timespec="seconds"),
            "cidades_solicitadas": len(alvos),
            "cidades_com_sucesso": len(resultados),
            "cidades_com_falha": len(alvos) - len(resultados),
            "duracao_segundos": duracao,
            "metodo": "GET server-side + cookies de regionalização (vivo_reg_*)",
        },
        "dados": resultados,
    }

    arq_out = os.path.join(OUTPUT_DIR, f"vivo_pre_{data_ext}.json")
    with open(arq_out, "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

    log_final = {
        "data_extracao": data_ext,
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "resumo": {
            "total": len(alvos),
            "sucesso": len(resultados),
            "falha": len(alvos) - len(resultados),
            "avisos": sum(1 for l in logger if l["nivel"] == "AVISO"),
            "erros": sum(1 for l in logger if l["nivel"] == "ERRO"),
            "duracao_segundos": duracao,
        },
        "ocorrencias": logger,
    }
    arq_log = os.path.join(LOGS_DIR, f"vivo_pre_logs_{data_ext}.json")
    with open(arq_log, "w", encoding="utf-8") as f:
        json.dump(log_final, f, ensure_ascii=False, indent=2)

    print(f"\n[{datetime.now():%H:%M:%S}] Concluído em {duracao}s")
    print(f"  Sucesso : {len(resultados)}/{len(alvos)}")
    print(f"  Dados   : {arq_out}")
    print(f"  Logs    : {arq_log}")
    if log_final["resumo"]["erros"]:
        print(f"  ATENÇÃO : {log_final['resumo']['erros']} erro(s) — confira o log.")


if __name__ == "__main__":
    sys.exit(main())
