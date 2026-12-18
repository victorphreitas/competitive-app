#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
 tim_pre_scraper.py  -  Scraper de ofertas TIM Pre-Pago (27 capitais do Brasil)
================================================================================

ENGENHARIA REVERSA (o que foi descoberto analisando o HTML da pagina):

 1) A regionalizacao NAO depende de cookies de sessao/usuario. Ela e definida
    pelo PREFIXO DE UF NA URL:
        https://www.tim.com.br/{uf}/para-voce/planos/pre-pago
    Ex.: /ce/..., /rj/..., /sp/..., /am/...
    O cookie "state=ce" e apenas um espelho dessa escolha (o site grava o que
    voce selecionou no dropdown). O servidor responde pelo path.

 2) A tag <html> da resposta carrega os atributos de regiao:
        <html ... ddd="85,88" state="ce">
    Isso permite VALIDAR que a resposta veio realmente da regiao pedida.

 3) OS DADOS COMPLETOS DAS OFERTAS ESTAO EM UM <script> COM JSON:
        <script type="application/json" data-drupal-selector="drupal-settings-json">
    Dentro dele existe a chave "ofertas" -> lista de nodes Drupal com TODOS os
    campos da oferta (preco, franquia, validade, beneficios, DDDs, regioes...).
    Ou seja: 1 unica requisicao HTML por UF ja entrega o JSON estruturado.
    Nao e preciso Selenium/Playwright nem raspar card por card.

 4) O mesmo <script> traz ainda:
        "selectedState" -> UF ativa
        "regions"       -> mapa Estado -> UF -> lista de DDDs
        "states"        -> as 28 opcoes do dropdown (27 UFs + "sp-interior")

 5) NAO existe um endpoint unico com "o Brasil todo". O JSON embutido e sempre
    escopado na UF da URL. Por isso o scraper faz 27 requisicoes (1 por capital)
    e depois compara os payloads para te dizer se a oferta e nacional ou nao.

SAIDA:
    output/tim_pre_{YYYY-MM-DD}.json
    output/tim_pre_{YYYY-MM-DD}.csv
    logs/tim_pre_logs_{YYYY-MM-DD}.json
================================================================================
"""

import os
import re
import csv
import json
import time
import html
import hashlib
import random
from datetime import datetime

import requests

# ------------------------------------------------------------------------------
# CONFIGURACAO
# ------------------------------------------------------------------------------

BASE_URL = "https://www.tim.com.br/{uf}/para-voce/planos/pre-pago"
OUTPUT_DIR = "output"
LOGS_DIR = "logs"

TIMEOUT = 30
MAX_RETRIES = 3
DELAY_MIN = 1.2          # intervalo entre requisicoes (segundos)
DELAY_MAX = 2.8

HEADERS = {
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,image/apng,*/*;q=0.8,"
               "application/signed-exchange;v=b3;q=0.7"),
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Connection": "keep-alive",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": ("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/151.0.0.0 Mobile Safari/537.36"),
    "sec-ch-ua": '"Not=A?Brand";v="99", "Google Chrome";v="151", "Chromium";v="151"',
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"',
}

# 27 capitais (26 estados + Distrito Federal).
# "sp-interior" existe no dropdown do site mas NAO e capital -> fora da lista.
CAPITAIS = [
    {"uf": "ac", "estado": "Acre",                "capital": "Rio Branco",     "ddd_capital": "68"},
    {"uf": "al", "estado": "Alagoas",             "capital": "Maceió",         "ddd_capital": "82"},
    {"uf": "ap", "estado": "Amapá",               "capital": "Macapá",         "ddd_capital": "96"},
    {"uf": "am", "estado": "Amazonas",            "capital": "Manaus",         "ddd_capital": "92"},
    {"uf": "ba", "estado": "Bahia",               "capital": "Salvador",       "ddd_capital": "71"},
    {"uf": "ce", "estado": "Ceará",               "capital": "Fortaleza",      "ddd_capital": "85"},
    {"uf": "df", "estado": "Distrito Federal",    "capital": "Brasília",       "ddd_capital": "61"},
    {"uf": "es", "estado": "Espírito Santo",      "capital": "Vitória",        "ddd_capital": "27"},
    {"uf": "go", "estado": "Goiás",               "capital": "Goiânia",        "ddd_capital": "62"},
    {"uf": "ma", "estado": "Maranhão",            "capital": "São Luís",       "ddd_capital": "98"},
    {"uf": "mt", "estado": "Mato Grosso",         "capital": "Cuiabá",         "ddd_capital": "65"},
    {"uf": "ms", "estado": "Mato Grosso do Sul",  "capital": "Campo Grande",   "ddd_capital": "67"},
    {"uf": "mg", "estado": "Minas Gerais",        "capital": "Belo Horizonte", "ddd_capital": "31"},
    {"uf": "pa", "estado": "Pará",                "capital": "Belém",          "ddd_capital": "91"},
    {"uf": "pb", "estado": "Paraíba",             "capital": "João Pessoa",    "ddd_capital": "83"},
    {"uf": "pr", "estado": "Paraná",              "capital": "Curitiba",       "ddd_capital": "41"},
    {"uf": "pe", "estado": "Pernambuco",          "capital": "Recife",         "ddd_capital": "81"},
    {"uf": "pi", "estado": "Piauí",               "capital": "Teresina",       "ddd_capital": "86"},
    {"uf": "rj", "estado": "Rio de Janeiro",      "capital": "Rio de Janeiro", "ddd_capital": "21"},
    {"uf": "rn", "estado": "Rio Grande do Norte", "capital": "Natal",          "ddd_capital": "84"},
    {"uf": "rs", "estado": "Rio Grande do Sul",   "capital": "Porto Alegre",   "ddd_capital": "51"},
    {"uf": "ro", "estado": "Rondônia",            "capital": "Porto Velho",    "ddd_capital": "69"},
    {"uf": "rr", "estado": "Roraima",             "capital": "Boa Vista",      "ddd_capital": "95"},
    {"uf": "sc", "estado": "Santa Catarina",      "capital": "Florianópolis",  "ddd_capital": "48"},
    {"uf": "sp", "estado": "São Paulo",           "capital": "São Paulo",      "ddd_capital": "11"},
    {"uf": "se", "estado": "Sergipe",             "capital": "Aracaju",        "ddd_capital": "79"},
    {"uf": "to", "estado": "Tocantins",           "capital": "Palmas",         "ddd_capital": "63"},
]

# ------------------------------------------------------------------------------
# COLETOR DE OCORRENCIAS (para logs/tim_pre_logs_{DATA}.json)
# ------------------------------------------------------------------------------
# Lista unica preenchida durante toda a execucao. Nao interfere na extracao:
# apenas REGISTRA o que ja era impresso na tela.

OCORRENCIAS = []


def registrar(nivel, capital, uf, mensagem, **extra):
    """Registra uma ocorrencia (AVISO ou ERRO) para o arquivo de logs."""
    item = {
        "nivel": nivel,
        "capital": capital,
        "uf": (uf or "").upper(),
        "mensagem": mensagem,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }
    item.update(extra)
    OCORRENCIAS.append(item)


# ------------------------------------------------------------------------------
# HELPERS DE LOG BONITINHO
# ------------------------------------------------------------------------------

def banner(titulo, emoji="🚀"):
    print("\n" + "=" * 78)
    print(f"{emoji}  {titulo}")
    print("=" * 78)


def etapa(n, total, texto, emoji="🔹"):
    print(f"\n{emoji} [PASSO {n}/{total}] {texto}")
    print("-" * 78)


def log(msg, emoji="  "):
    print(f"{emoji} {msg}")


# ------------------------------------------------------------------------------
# HELPERS DE PARSING
# ------------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(raw):
    """Converte um trecho HTML em texto limpo."""
    if not raw:
        return ""
    txt = re.sub(r"<br\s*/?>", " ", raw, flags=re.I)
    txt = re.sub(r"</p\s*>", " ", txt, flags=re.I)
    txt = _TAG_RE.sub(" ", txt)
    txt = html.unescape(txt)
    txt = txt.replace("\xa0", " ")
    return _WS_RE.sub(" ", txt).strip()


def fv(node, campo, chave="value"):
    """Pega o primeiro valor de um campo Drupal (lista de dicts)."""
    v = node.get(campo)
    if isinstance(v, list) and v:
        item = v[0]
        if isinstance(item, dict):
            return item.get(chave)
    return None


def fall(node, campo, chave="value"):
    """Pega todos os valores de um campo Drupal."""
    v = node.get(campo)
    out = []
    if isinstance(v, list):
        for item in v:
            if isinstance(item, dict) and item.get(chave) is not None:
                out.append(item[chave])
    return out


def extrair_drupal_settings(html_text):
    """Extrai e parseia o <script> drupal-settings-json."""
    m = re.search(
        r'<script[^>]*data-drupal-selector="drupal-settings-json"[^>]*>(.*?)</script>',
        html_text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def extrair_regiao_do_html(html_text):
    """Le os atributos ddd="" e state="" da tag <html> (validacao de regiao)."""
    m = re.search(r'ddd="([0-9,\s]{2,60})"\s*state="([a-z\-]+)"', html_text)
    if m:
        ddds = [d.strip() for d in m.group(1).split(",") if d.strip()]
        return m.group(2), ddds
    return None, []


def extrair_beneficios_modal(node):
    """
    O modal 'Conferir todos os benefícios' vem renderizado dentro do campo
    field_layout_canvas_segundo. Cada item tem um bloco:
        <div class="coh-column lista-item-nome ...">  TITULO
        <div class="coh-column lista-item-descricao ...">  DESCRICAO
    """
    canvas = node.get("field_layout_canvas_segundo") or ""
    if not isinstance(canvas, str) or not canvas:
        return []

    # o campo vem com entidades escapadas (\u003C etc) ja resolvidas pelo json.loads
    blocos = re.split(r'lista-item-nome', canvas)[1:]
    beneficios = []
    for b in blocos:
        titulo = ""
        desc = ""
        mt = re.search(r'<div class="coh-wysiwyg"[^>]*>(.*?)</div>', b, re.S)
        if mt:
            titulo = strip_html(mt.group(1))
        md = re.search(r'lista-item-descricao.*?<div class="coh-wysiwyg"[^>]*>(.*?)</div>',
                       b, re.S)
        if md:
            desc = strip_html(md.group(1))
        if titulo:
            beneficios.append({"titulo": titulo, "descricao": desc})
    return beneficios


def parse_preco(valor_str):
    """'30,00' -> 30.0"""
    if not valor_str:
        return None
    s = str(valor_str).strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_gb(titulo):
    """'16GB' -> 16.0"""
    if not titulo:
        return None
    m = re.search(r"([\d.,]+)\s*GB", titulo, re.I)
    if m:
        try:
            return float(m.group(1).replace(",", "."))
        except ValueError:
            return None
    return None


def parse_validade(texto_preco):
    """'R$ 30 por 30 dias' -> 30"""
    if not texto_preco:
        return None
    m = re.search(r"por\s+(\d+)\s*dias?", texto_preco, re.I)
    return int(m.group(1)) if m else None


# ------------------------------------------------------------------------------
# NORMALIZACAO DA OFERTA
# ------------------------------------------------------------------------------

def normalizar_oferta(node, ctx):
    """Transforma um node Drupal 'oferta' numa linha limpa e tabular."""
    titulo_franquia = fv(node, "field_titulo")
    texto_preco = strip_html(fv(node, "field_preco_principal_7_1_3"))
    # o texto de preco tem varias linhas de marketing; a 1a frase e o preco/validade
    linha_preco = texto_preco.split("Sua recarga")[0].strip() if texto_preco else ""

    beneficios_modal = extrair_beneficios_modal(node)

    return {
        # --- identificacao / contexto regional ---
        "data_extracao": ctx["data_extracao"],
        "operadora": "TIM",
        "segmento": "Pré-pago",
        "uf": ctx["uf"],
        "estado": ctx["estado"],
        "capital": ctx["capital"],
        "ddd_capital": ctx["ddd_capital"],
        "uf_confirmada_pelo_site": ctx["uf_confirmada"],
        "ddds_da_pagina": ",".join(ctx["ddds_pagina"]),
        "url": ctx["url"],

        # --- identificacao da oferta ---
        "node_id": fv(node, "nid"),
        "titulo_interno": fv(node, "title"),
        "nome_oferta": strip_html(fv(node, "field_subtitle")),
        "franquia_label": titulo_franquia,
        "franquia_gb": parse_gb(titulo_franquia),
        "franquia_detalhe": strip_html(fv(node, "field_information_text")),

        # --- precificacao ---
        "preco_recarga": parse_preco(fv(node, "field_preco_card_oferta")),
        "preco_label": linha_preco,
        "validade_dias": parse_validade(linha_preco),

        # --- posicionamento / merchandising ---
        "ordem_card": fv(node, "field_peso"),
        "tag_destaque": fv(node, "field_melhor_oferta"),
        "beneficio_destaque": ", ".join(
            n[0]["value"] if isinstance(n, list) and n else ""
            for n in [b.get("name") for b in (node.get("field_beneficios_destaque") or [])]
        ).strip(", "),
        "beneficio_destaque_desc": fv(node, "field_desc_beneficios_destaque"),

        # --- cobertura ---
        "qtd_regioes_elegiveis": len(node.get("field_regioes") or []),
        "qtd_ddds_elegiveis": len(node.get("field_oferta_ddd") or []),

        # --- beneficios detalhados (modal) ---
        "qtd_beneficios_detalhados": len(beneficios_modal),
        "beneficios_detalhados": " | ".join(
            f"{b['titulo']}: {b['descricao']}" if b["descricao"] else b["titulo"]
            for b in beneficios_modal
        ),
    }


# ------------------------------------------------------------------------------
# REQUISICAO
# ------------------------------------------------------------------------------

def baixar_pagina(session, uf, capital_nome=""):
    """GET com retry/backoff. Retorna (html_text, url) ou (None, url)."""
    url = BASE_URL.format(uf=uf)
    for tentativa in range(1, MAX_RETRIES + 1):
        try:
            r = session.get(url, headers=HEADERS, timeout=TIMEOUT)
            if r.status_code == 200 and len(r.text) > 5000:
                r.encoding = r.encoding or "utf-8"
                return r.text, url
            log(f"⚠️  HTTP {r.status_code} (tentativa {tentativa}/{MAX_RETRIES})", "  ")
            registrar("AVISO", capital_nome, uf,
                      f"HTTP {r.status_code} ou corpo muito curto "
                      f"(tentativa {tentativa}/{MAX_RETRIES}).",
                      url=url, status_http=r.status_code, bytes_recebidos=len(r.text))
        except requests.RequestException as e:
            log(f"⚠️  Falha de rede: {type(e).__name__} (tentativa {tentativa}/{MAX_RETRIES})", "  ")
            registrar("AVISO", capital_nome, uf,
                      f"Falha de rede: {type(e).__name__}: {e} "
                      f"(tentativa {tentativa}/{MAX_RETRIES}).",
                      url=url)
        time.sleep(2 * tentativa)
    return None, url


def processar_uf(session, capital, data_extracao):
    """Baixa + parseia uma UF. Retorna (lista_ofertas, assinatura_hash, status)."""
    uf = capital["uf"]
    etiqueta = f"{capital['capital']}/{uf.upper()}"

    log(f"🌐 GET {BASE_URL.format(uf=uf)}", "  ")
    html_text, url = baixar_pagina(session, uf, capital["capital"])
    if not html_text:
        log(f"❌ {etiqueta}: nao foi possivel baixar a pagina.", "  ")
        registrar("ERRO", capital["capital"], uf,
                  f"Não foi possível baixar a página após {MAX_RETRIES} tentativas.",
                  url=url, status="erro_download")
        return [], None, "erro_download"

    log(f"📦 HTML recebido: {len(html_text):,} bytes".replace(",", "."), "  ")

    uf_conf, ddds_pagina = extrair_regiao_do_html(html_text)
    if uf_conf:
        ok = "✅" if uf_conf == uf else "⚠️ "
        log(f"{ok} Regiao confirmada pelo site: state='{uf_conf}' | DDDs={','.join(ddds_pagina)}", "  ")
        if uf_conf != uf:
            registrar("AVISO", capital["capital"], uf,
                      f"UF renderizada pelo site difere da solicitada "
                      f"(site='{uf_conf}', solicitada='{uf}'). Dados coletados mesmo assim.",
                      url=url, uf_retornada=uf_conf)
    else:
        log("⚠️  Nao encontrei os atributos state/ddd na tag <html>.", "  ")
        registrar("AVISO", capital["capital"], uf,
                  "Atributos state/ddd não encontrados na tag <html>; "
                  "não foi possível confirmar a região.",
                  url=url)

    settings = extrair_drupal_settings(html_text)
    if not settings:
        log("❌ <script> drupal-settings-json nao encontrado.", "  ")
        registrar("ERRO", capital["capital"], uf,
                  "<script data-drupal-selector='drupal-settings-json'> não encontrado "
                  "ou JSON inválido.",
                  url=url, status="sem_json")
        return [], None, "sem_json"

    nodes = settings.get("ofertas") or []
    log(f"🔍 JSON embutido localizado -> {len(nodes)} oferta(s) na chave 'ofertas'.", "  ")
    if not nodes:
        registrar("AVISO", capital["capital"], uf,
                  "JSON embutido encontrado, porém a chave 'ofertas' está vazia.",
                  url=url)

    ctx = {
        "data_extracao": data_extracao,
        "uf": uf,
        "estado": capital["estado"],
        "capital": capital["capital"],
        "ddd_capital": capital["ddd_capital"],
        "uf_confirmada": uf_conf or "",
        "ddds_pagina": ddds_pagina,
        "url": url,
    }

    ofertas = [normalizar_oferta(n, ctx) for n in nodes]
    ofertas.sort(key=lambda o: (o["ordem_card"] or "99", o["preco_recarga"] or 0))

    for o in ofertas:
        preco = f"R$ {o['preco_recarga']:.2f}".replace(".", ",") if o["preco_recarga"] else "s/ preço"
        val = f"{o['validade_dias']}d" if o["validade_dias"] else "s/ validade"
        tag = f"  🏷️  {o['tag_destaque']}" if o["tag_destaque"] else ""
        log(f"💳 {o['nome_oferta']} | {o['franquia_label']} | {preco} | {val}{tag}", "    ")

    # assinatura do "conteudo comercial" da UF, pra detectar se e nacional
    base = json.dumps(
        [{k: o[k] for k in ("node_id", "nome_oferta", "franquia_label",
                            "preco_recarga", "validade_dias", "tag_destaque")}
         for o in ofertas],
        sort_keys=True, ensure_ascii=False)
    assinatura = hashlib.md5(base.encode("utf-8")).hexdigest()

    return ofertas, assinatura, "ok"


# ------------------------------------------------------------------------------
# EXPORTACAO
# ------------------------------------------------------------------------------

CSV_COLUNAS = [
    "data_extracao", "operadora", "segmento", "uf", "estado", "capital",
    "ddd_capital", "uf_confirmada_pelo_site", "ddds_da_pagina",
    "node_id", "titulo_interno", "nome_oferta",
    "franquia_label", "franquia_gb", "franquia_detalhe",
    "preco_recarga", "preco_label", "validade_dias",
    "ordem_card", "tag_destaque", "beneficio_destaque", "beneficio_destaque_desc",
    "qtd_regioes_elegiveis", "qtd_ddds_elegiveis",
    "qtd_beneficios_detalhados", "beneficios_detalhados", "url",
]


def salvar(ofertas, meta, stamp):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    json_path = os.path.join(OUTPUT_DIR, f"tim_pre_{stamp}.json")
    csv_path = os.path.join(OUTPUT_DIR, f"tim_pre_{stamp}.csv")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({"metadata": meta, "ofertas": ofertas}, f,
                  ensure_ascii=False, indent=2)

    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUNAS, extrasaction="ignore")
        w.writeheader()
        w.writerows(ofertas)

    return json_path, csv_path


def salvar_logs(stamp, total, sucesso, falha, duracao_segundos):
    """Grava logs/tim_pre_logs_{YYYY-MM-DD}.json com o resumo e as ocorrencias."""
    os.makedirs(LOGS_DIR, exist_ok=True)
    log_path = os.path.join(LOGS_DIR, f"tim_pre_logs_{stamp}.json")

    conteudo = {
        "data_extracao": stamp,
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "resumo": {
            "total": total,
            "sucesso": sucesso,
            "falha": falha,
            "avisos": sum(1 for o in OCORRENCIAS if o["nivel"] == "AVISO"),
            "erros": sum(1 for o in OCORRENCIAS if o["nivel"] == "ERRO"),
            "duracao_segundos": duracao_segundos,
        },
        "ocorrencias": OCORRENCIAS,
    }

    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(conteudo, f, ensure_ascii=False, indent=2)

    return log_path


# ------------------------------------------------------------------------------
# MAIN
# ------------------------------------------------------------------------------

def main():
    inicio = time.time()
    agora = datetime.now()
    stamp = agora.strftime("%Y-%m-%d")                      # somente dia/mes/ano
    data_extracao = agora.strftime("%Y-%m-%d %H:%M:%S")

    banner("TIM PRÉ-PAGO • SCRAPER DE OFERTAS • 27 CAPITAIS", "📡")
    log(f"🕒 Início da extração : {data_extracao}")
    log(f"🎯 Alvo               : {BASE_URL.format(uf='{uf}')}")
    log(f"🏙️  Capitais na fila   : {len(CAPITAIS)}")
    log(f"🧠 Estratégia         : 1 GET por UF → JSON embutido (drupal-settings-json)")

    etapa(1, 3, "COLETANDO AS 27 CAPITAIS", "📥")

    session = requests.Session()
    todas = []
    assinaturas = {}
    falhas = []

    for i, cap in enumerate(CAPITAIS, start=1):
        print()
        log(f"[{i:02d}/{len(CAPITAIS)}] 📍 {cap['capital']} - {cap['uf'].upper()} "
            f"(DDD {cap['ddd_capital']})", "")
        ofertas, assinatura, status = processar_uf(session, cap, data_extracao)

        if status != "ok":
            falhas.append(f"{cap['capital']}/{cap['uf'].upper()} ({status})")
        else:
            todas.extend(ofertas)
            assinaturas.setdefault(assinatura, []).append(cap["uf"].upper())

        if i < len(CAPITAIS):
            pausa = random.uniform(DELAY_MIN, DELAY_MAX)
            log(f"⏳ Aguardando {pausa:.1f}s para não martelar o servidor...", "  ")
            time.sleep(pausa)

    etapa(2, 3, "ANALISANDO DIFERENÇAS ENTRE AS REGIÕES", "🔬")

    if not assinaturas:
        log("❌ Nenhuma UF retornou dados. Abortando.", "  ")
        registrar("ERRO", "-", "-",
                  "Nenhuma UF retornou dados. Execução abortada antes da gravação "
                  "dos arquivos de saída.")
        log_path = salvar_logs(stamp, len(CAPITAIS), 0, len(CAPITAIS),
                               round(time.time() - inicio, 1))
        log(f"🧾 Log gravado  : {log_path}", "  ")
        return

    if len(assinaturas) == 1:
        ufs = list(assinaturas.values())[0]
        log(f"🇧🇷 OFERTA NACIONAL: as {len(ufs)} capitais coletadas têm "
            f"EXATAMENTE o mesmo portfólio (preço, franquia e validade).", "  ")
    else:
        log(f"🗺️  ATENÇÃO: encontrei {len(assinaturas)} portfólios DIFERENTES "
            f"entre as capitais:", "  ")
        for idx, (h, ufs) in enumerate(assinaturas.items(), start=1):
            log(f"Grupo {idx} ({len(ufs)} UFs): {', '.join(sorted(ufs))}", "    ")

    ufs_ok = len({o["uf"] for o in todas})
    log(f"📊 Total de linhas coletadas : {len(todas)}", "  ")
    log(f"📊 UFs com sucesso           : {ufs_ok}/{len(CAPITAIS)}", "  ")
    if falhas:
        log(f"⚠️  Falhas                   : {', '.join(falhas)}", "  ")

    precos = sorted({o["preco_recarga"] for o in todas if o["preco_recarga"]})
    if precos:
        log(f"💰 Faixa de preços           : R$ {min(precos):.2f} a R$ {max(precos):.2f}"
            .replace(".", ","), "  ")
    nomes = sorted({o["nome_oferta"] for o in todas if o["nome_oferta"]})
    log(f"🏷️  Planos distintos          : {', '.join(nomes) if nomes else '-'}", "  ")

    etapa(3, 3, "GRAVANDO ARQUIVOS DE SAÍDA", "💾")

    meta = {
        "operadora": "TIM",
        "segmento": "Pré-pago",
        "data_extracao": data_extracao,
        "url_padrao": BASE_URL.format(uf="{uf}"),
        "metodo": "GET HTML + parse do <script data-drupal-selector='drupal-settings-json'>",
        "capitais_solicitadas": len(CAPITAIS),
        "capitais_com_sucesso": ufs_ok,
        "falhas": falhas,
        "total_ofertas": len(todas),
        "portfolios_distintos": len(assinaturas),
        "oferta_nacional": len(assinaturas) == 1,
        "grupos_regionais": {f"grupo_{i}": sorted(u)
                             for i, u in enumerate(assinaturas.values(), start=1)},
        "duracao_segundos": round(time.time() - inicio, 1),
    }

    json_path, csv_path = salvar(todas, meta, stamp)
    log(f"✅ JSON gravado : {json_path}", "  ")
    log(f"✅ CSV  gravado : {csv_path}", "  ")

    log_path = salvar_logs(stamp, len(CAPITAIS), ufs_ok, len(CAPITAIS) - ufs_ok,
                           meta["duracao_segundos"])
    log(f"🧾 Log  gravado : {log_path}", "  ")
    if OCORRENCIAS:
        log(f"⚠️  {len(OCORRENCIAS)} ocorrência(s) registrada(s) no log.", "  ")

    banner(f"CONCLUÍDO EM {meta['duracao_segundos']}s • "
           f"{len(todas)} OFERTAS • {ufs_ok} CAPITAIS", "🏁")


if __name__ == "__main__":
    main()
