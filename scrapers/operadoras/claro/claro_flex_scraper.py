#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
claro_flex_scraper_v2.py

OBJETIVO
    Extrair as ofertas do card_360 "Claro flex movel" de
    https://www.claro.com.br/celular/flex considerando o NOVO seletor do card
    (div.mdn-Card-bottom-selectors: "Anual (20% de desconto)" / "Mensal (sem
    fidelidade)") e gerar UM REGISTRO POR (oferta x estado do seletor),
    replicado para as 27 capitais:
        output/claro_controle_flex_v2_<data>.json
        output/claro_controle_flex_v2_<data>.csv

ENGENHARIA REVERSA DO SELETOR (validado no new_response.html de 17/11/2026)
    - O seletor e renderizado no cliente (React). No HTML do SSR so existe a
      regra CSS ".mdn-Card-bottom-selectors"; nao ha <input radio> no DOM.
    - TODOS os estados ja vem no __NEXT_DATA__: cada card tem card["actions"]
      com UMA action por opcao do seletor. A action traz:
          radioValue  -> rotulo do botao ("Anual (20% de desconto)" / "Mensal ...")
          price       -> {prefix: "De ~R$ 44,90~ por:", price: "34,90/mes", ...}
          button[]    -> URL de contratacao especifica do estado (alias *-anual)
          link[]      -> "Mais detalhes" (modal)
    - Clicar no botao so troca qual action e exibida. Logo NAO e preciso
      navegador/Playwright nem request extra: 1 GET cobre todos os estados.
    - Hoje heading/detail (GB e beneficios) ficam no nivel do CARD e nao mudam
      entre estados. Se a Claro passar a colocar heading/detail/chips/description
      dentro da action, o script usa o valor da action (override) e registra
      no log; caso contrario herda do card. Nada e inferido.

MUDANCA DE SECAO ALVO
    O v1 buscava "Planos Claro flex". No HTML novo essa secao tem 3 cards
    (50/55/80GB) e NAO tem o 40GB. Os 4 cards exibidos no site (40/50/55/80GB)
    estao no card_360 "Claro flex movel" (body[2]). Por isso o default mudou;
    use --secao para escolher outra.

QUEBRA DE COMPATIBILIDADE COM O v1
    O v1 pegava o preco da PRIMEIRA action com price. Com o seletor, a primeira
    action passou a ser a Anual -> o v1 reportaria 34,90 como preco mensal do
    40GB sem avisar. O v2 resolve isso explicitamente com o campo "modalidade".

RESTRICAO
    Nao inventa dado. Campos comerciais vem do __NEXT_DATA__. Campos
    administrativos (operadora, segmento, data_extracao, cidade, uf, ddd) sao
    rotulos de catalogo. Escopo nacional herdado da validacao do v1.

USO
    python claro_flex_scraper_v2.py
    python claro_flex_scraper_v2.py --input new_response.html
    python claro_flex_scraper_v2.py --secao "Planos Claro flex"
    python claro_flex_scraper_v2.py --cidades municipios_br.json --save-html
"""


from __future__ import annotations


import argparse
import csv
import hashlib
import html as ihtml
import json
import logging
import os
import platform
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


try:
    import requests
except ImportError:
    raise SystemExit("Erro: 'requests' nao encontrado. Instale com: pip install requests")


try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None


# =============================================================================
# CONSTANTES DE CATALOGO
# =============================================================================
URL = "https://www.claro.com.br/celular/flex"
OPERADORA = "Claro"
SEGMENTO = "Controle"          # rotulo de catalogo solicitado
PRODUTO = "Claro Flex"
ESCOPO_OFERTA = "nacional"     # validado: oferta nao varia por cidade
SECAO_ALVO = "Claro flex móvel"   # default; sobrescrevivel via --secao


OUTPUT_DIR = Path("output")
LOG_DIR = OUTPUT_DIR / "logs"
NOME_BASE = "claro_controle_flex_v2"   # a data de extracao e anexada em runtime


HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
    ),
}


# 27 capitais (26 estados + DF)
CAPITAIS: List[Dict[str, str]] = [
    {"cidade": "Rio Branco",     "uf": "AC", "ddd": "68", "regiao": "Norte"},
    {"cidade": "Maceió",         "uf": "AL", "ddd": "82", "regiao": "Nordeste"},
    {"cidade": "Macapá",         "uf": "AP", "ddd": "96", "regiao": "Norte"},
    {"cidade": "Manaus",         "uf": "AM", "ddd": "92", "regiao": "Norte"},
    {"cidade": "Salvador",       "uf": "BA", "ddd": "71", "regiao": "Nordeste"},
    {"cidade": "Fortaleza",      "uf": "CE", "ddd": "85", "regiao": "Nordeste"},
    {"cidade": "Brasília",       "uf": "DF", "ddd": "61", "regiao": "Centro-Oeste"},
    {"cidade": "Vitória",        "uf": "ES", "ddd": "27", "regiao": "Sudeste"},
    {"cidade": "Goiânia",        "uf": "GO", "ddd": "62", "regiao": "Centro-Oeste"},
    {"cidade": "São Luís",       "uf": "MA", "ddd": "98", "regiao": "Nordeste"},
    {"cidade": "Cuiabá",         "uf": "MT", "ddd": "65", "regiao": "Centro-Oeste"},
    {"cidade": "Campo Grande",   "uf": "MS", "ddd": "67", "regiao": "Centro-Oeste"},
    {"cidade": "Belo Horizonte", "uf": "MG", "ddd": "31", "regiao": "Sudeste"},
    {"cidade": "Belém",          "uf": "PA", "ddd": "91", "regiao": "Norte"},
    {"cidade": "João Pessoa",    "uf": "PB", "ddd": "83", "regiao": "Nordeste"},
    {"cidade": "Curitiba",       "uf": "PR", "ddd": "41", "regiao": "Sul"},
    {"cidade": "Recife",         "uf": "PE", "ddd": "81", "regiao": "Nordeste"},
    {"cidade": "Teresina",       "uf": "PI", "ddd": "86", "regiao": "Nordeste"},
    {"cidade": "Rio de Janeiro", "uf": "RJ", "ddd": "21", "regiao": "Sudeste"},
    {"cidade": "Natal",          "uf": "RN", "ddd": "84", "regiao": "Nordeste"},
    {"cidade": "Porto Alegre",   "uf": "RS", "ddd": "51", "regiao": "Sul"},
    {"cidade": "Porto Velho",    "uf": "RO", "ddd": "69", "regiao": "Norte"},
    {"cidade": "Boa Vista",      "uf": "RR", "ddd": "95", "regiao": "Norte"},
    {"cidade": "Florianópolis",  "uf": "SC", "ddd": "48", "regiao": "Sul"},
    {"cidade": "São Paulo",      "uf": "SP", "ddd": "11", "regiao": "Sudeste"},
    {"cidade": "Aracaju",        "uf": "SE", "ddd": "79", "regiao": "Nordeste"},
    {"cidade": "Palmas",         "uf": "TO", "ddd": "63", "regiao": "Norte"},
]


# =============================================================================
# LOGGING (camada de observabilidade - nao interfere na logica de extracao)
# =============================================================================
log = logging.getLogger("claro_flex_v2")
log.setLevel(logging.DEBUG)
log.propagate = False
log.addHandler(logging.NullHandler())   # evita saida antes da configuracao


class _ContadorHandler(logging.Handler):
    """Conta avisos e erros para o resumo final da execucao."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.avisos = 0
        self.erros = 0

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= logging.ERROR:
            self.erros += 1
        elif record.levelno >= logging.WARNING:
            self.avisos += 1


class _ConsoleFmt(logging.Formatter):
    """Console enxuto: so a mensagem, sem traceback (o traceback vai pro arquivo)."""

    def format(self, record: logging.LogRecord) -> str:
        return f"[{record.levelname}] {record.getMessage()}"


_contador = _ContadorHandler()
_log_path: Optional[Path] = None


def configurar_log(stamp: str) -> Path:
    """Cria output/logs/<NOME_BASE>_<stamp>.log e liga os handlers."""
    global _log_path
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _log_path = LOG_DIR / f"{NOME_BASE}_{stamp}.log"

    fh = logging.FileHandler(_log_path, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(funcName)-24s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))

    ch = logging.StreamHandler(sys.stderr)
    ch.setLevel(logging.WARNING)
    ch.setFormatter(_ConsoleFmt())

    log.addHandler(fh)
    log.addHandler(ch)
    log.addHandler(_contador)
    return _log_path


def log_ambiente(args: argparse.Namespace) -> None:
    log.info("=" * 78)
    log.info("INICIO DA EXECUCAO - %s / %s / %s", OPERADORA, SEGMENTO, PRODUTO)
    log.info("python=%s | so=%s | requests=%s | bs4=%s",
             platform.python_version(), platform.platform(),
             getattr(requests, "__version__", "?"),
             "disponivel" if BeautifulSoup is not None else "AUSENTE (fallback regex)")
    log.info("cwd=%s", os.getcwd())
    log.info("args: input=%s | cidades=%s | save_html=%s",
             args.input, args.cidades, args.save_html)
    log.info("secao alvo: %s", getattr(args, "secao", SECAO_ALVO))
    if BeautifulSoup is None:
        log.warning("BeautifulSoup nao instalado: parse usara fallback por regex")


def auditar_ofertas(ofertas: List[Dict[str, Any]]) -> None:
    """Somente leitura: sinaliza campos vazios/suspeitos em cada oferta."""
    nomes = Counter((o.get("nome_oferta"), o.get("modalidade")) for o in ofertas)
    for o in ofertas:
        tag = (f"oferta[{o.get('posicao')}.{o.get('posicao_seletor')}] "
               f"'{o.get('nome_oferta')}' [{o.get('modalidade')}]")
        log.info("%s | preco=%s (txt=%r) | de=%s | gb=%s | apps=%s | url=%s",
                 tag, o.get("preco_mensal"), o.get("preco_texto_original"),
                 o.get("preco_de"),
                 o.get("franquia_gb"), o.get("apps_inclusos"),
                 o.get("url_contratacao"))
        if not o.get("nome_oferta"):
            log.warning("%s sem nome_oferta (heading vazio no CMS)", tag)
        if o.get("preco_mensal") is None:
            log.warning("%s sem preco_mensal (price ausente ou nao parseavel: %r)",
                        tag, o.get("preco_texto_original"))
        elif o["preco_mensal"] <= 0:
            log.warning("%s com preco_mensal <= 0: %s", tag, o["preco_mensal"])
        if o.get("franquia_gb") is None:
            log.warning("%s sem franquia_gb (nome nao contem 'NNGB')", tag)
        if not o.get("url_contratacao"):
            log.warning("%s sem url_contratacao (nenhum botao com URL)", tag)
        if not o.get("detalhes"):
            log.warning("%s sem detalhes (lista 'detail' vazia)", tag)
        if not o.get("modalidade"):
            log.warning("%s sem radioValue (card sem seletor ou action sem rotulo)", tag)
    for (nome, mod), qtd in nomes.items():
        if qtd > 1:
            log.warning("oferta duplicada: '%s' [%s] aparece %d vezes", nome, mod, qtd)
    # cada card deve expor o mesmo conjunto de estados do seletor
    estados_por_card: Dict[Any, set] = {}
    for o in ofertas:
        estados_por_card.setdefault(o.get("uid_cms"), set()).add(o.get("modalidade"))
    conjuntos = {frozenset(v) for v in estados_por_card.values()}
    if len(conjuntos) > 1:
        log.warning("cards com estados de seletor diferentes: %s",
                    {k: sorted(map(str, v)) for k, v in estados_por_card.items()})


def auditar_cidades(cidades: Any) -> None:
    """Somente leitura: valida a lista de cidades antes da replicacao."""
    if not isinstance(cidades, list):
        log.error("lista de cidades nao e uma lista JSON (tipo=%s)",
                  type(cidades).__name__)
        return
    if not cidades:
        log.error("lista de cidades vazia: nenhum registro sera gerado")
        return
    obrigatorios = ("cidade", "uf", "ddd")
    chaves: Counter = Counter()
    for i, cid in enumerate(cidades):
        if not isinstance(cid, dict):
            log.error("cidade[%d] nao e objeto JSON: %r", i, cid)
            continue
        faltando = [k for k in obrigatorios if not cid.get(k)]
        if faltando:
            log.error("cidade[%d] %r sem campo(s) obrigatorio(s): %s "
                      "(chaves presentes: %s)", i, cid.get("cidade"),
                      faltando, sorted(cid.keys()))
        uf = str(cid.get("uf") or "")
        ddd = str(cid.get("ddd") or "")
        if uf and not re.fullmatch(r"[A-Z]{2}", uf):
            log.warning("cidade[%d] %r com UF fora do padrao: %r", i, cid.get("cidade"), uf)
        if ddd and not re.fullmatch(r"\d{2}", ddd):
            log.warning("cidade[%d] %r com DDD fora do padrao: %r", i, cid.get("cidade"), ddd)
        if not cid.get("regiao"):
            log.warning("cidade[%d] %r sem regiao (campo opcional, ficara vazio)",
                        i, cid.get("cidade"))
        chaves[(cid.get("cidade"), cid.get("uf"))] += 1
    for (nome, uf), qtd in chaves.items():
        if qtd > 1:
            log.warning("cidade duplicada: %s/%s aparece %d vezes", nome, uf, qtd)
    log.info("auditoria de cidades concluida: %d entradas", len(cidades))


def auditar_registros(registros: List[Dict[str, Any]],
                      cidades: List[Dict[str, str]],
                      ofertas: List[Dict[str, Any]]) -> None:
    """Confere, cidade a cidade, se cada uma recebeu todas as ofertas."""
    por_cidade = Counter((r.get("cidade"), r.get("uf")) for r in registros)
    esperado = len(ofertas)
    for cid in cidades:
        chave = (cid.get("cidade"), cid.get("uf"))
        qtd = por_cidade.get(chave, 0)
        if qtd == 0:
            log.error("cidade %s/%s: 0 registros gerados", *chave)
        elif qtd % esperado != 0:
            log.warning("cidade %s/%s: %d registros (esperado multiplo de %d)",
                        chave[0], chave[1], qtd, esperado)
        else:
            log.info("cidade %s/%s (DDD %s): OK - %d registros",
                     chave[0], chave[1], cid.get("ddd"), qtd)
    total_esperado = len(cidades) * esperado
    if len(registros) != total_esperado:
        log.error("total de registros %d difere do esperado %d (%d cidades x %d ofertas)",
                  len(registros), total_esperado, len(cidades), esperado)


def verificar_saidas(json_path: Path, csv_path: Path, total_registros: int) -> None:
    """Somente leitura: rele os arquivos gravados e confere integridade."""
    try:
        dados = json.loads(json_path.read_text(encoding="utf-8"))
        n_json = len(dados.get("registros", []))
        log.info("JSON gravado: %s (%d bytes, %d registros)",
                 json_path.resolve(), json_path.stat().st_size, n_json)
        if n_json != total_registros:
            log.error("JSON com %d registros, esperado %d", n_json, total_registros)
    except Exception:
        log.exception("falha ao reler o JSON gravado: %s", json_path)

    try:
        with csv_path.open("r", newline="", encoding="utf-8-sig") as fh:
            n_csv = sum(1 for _ in csv.DictReader(fh))
        log.info("CSV gravado: %s (%d bytes, %d linhas de dados)",
                 csv_path.resolve(), csv_path.stat().st_size, n_csv)
        if n_csv != total_registros:
            log.error("CSV com %d linhas, esperado %d", n_csv, total_registros)
    except Exception:
        log.exception("falha ao reler o CSV gravado: %s", csv_path)


def log_resumo(rc: Optional[int], duracao_s: float) -> None:
    if _log_path is None:
        return
    if rc == 0 and _contador.erros == 0:
        status = "SUCESSO COM AVISOS" if _contador.avisos else "SUCESSO"
    else:
        status = "FALHA"
    log.info("-" * 78)
    log.info("RESUMO | status=%s | exit_code=%s | avisos=%d | erros=%d | duracao=%.2fs",
             status, rc, _contador.avisos, _contador.erros, duracao_s)
    log.info("FIM DA EXECUCAO")
    print(f"[LOG] {status} | avisos={_contador.avisos} | erros={_contador.erros} "
          f"| {_log_path.resolve()}")
    for h in list(log.handlers):
        h.flush()


# =============================================================================
# HELPERS DE PARSE
# =============================================================================
def html_to_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    if BeautifulSoup is not None:
        return " ".join(BeautifulSoup(value, "html.parser").get_text(" ", strip=True).split())
    value = re.sub(r"<br\s*/?>", " ", value, flags=re.I)
    return " ".join(ihtml.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def rich_text(value: Any) -> Any:
    """Extrai texto de objetos ricos do CMS (heading, description, chips)."""
    if value is None:
        return None
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, list):
        parts = [str(p) for p in (rich_text(v) for v in value) if p not in (None, "")]
        return " ".join(parts) if parts else None
    if isinstance(value, dict):
        ch = value.get("children")
        if isinstance(ch, str):
            return " ".join(ch.split())
        if ch is not None:
            return rich_text(ch)
        if isinstance(value.get("text"), str):
            return " ".join(value["text"].split())
        if isinstance(value.get("content"), str):
            return html_to_text(value["content"])
    return None


def normalize_group(group: Any) -> Any:
    """Normaliza o campo 'group' dos detalhes (valor, brandGroup ou icon)."""
    if group is None or isinstance(group, (str, int, float, bool)):
        return group
    if not isinstance(group, dict):
        return group
    if "value" in group:
        return group.get("value")
    if isinstance(group.get("brandGroup"), list):
        return {
            "tipo": "apps",
            "itens": [i.get("alt") for i in group["brandGroup"]
                      if isinstance(i, dict) and i.get("alt")],
        }
    if "icon" in group:
        return {"tipo": "icone", "icon": group.get("icon")}
    return group


def normalize_detail(detail: Any) -> Dict[str, Any]:
    if not isinstance(detail, dict):
        return {"raw": detail}
    nested = None
    if isinstance(detail.get("detail"), list):
        nested = [normalize_detail(d) for d in detail["detail"]]
    return {
        "label": detail.get("label") or detail.get("title"),
        "descricao": rich_text(detail.get("description")),
        "icone": detail.get("icon"),
        "valor": normalize_group(detail.get("group")) if "group" in detail else None,
        "detalhes_aninhados": nested,
    }


def preco_para_float(valor: Any) -> Optional[float]:
    """Converte '44,90' / 'R$ 119,90' / 'R$ 164,90/mês' -> 44.90 / 119.90 / 164.90."""
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    txt = str(valor)
    m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s*[,.]\s*(\d{2})", txt)
    if m:
        inteiro = m.group(1).replace(".", "")
        return float(f"{inteiro}.{m.group(2)}")
    m = re.search(r"(\d+)", txt.replace(".", ""))
    return float(m.group(1)) if m else None


def extrair_gb(texto: Any) -> Optional[int]:
    """'35GB' -> 35 ; '500 Mega' -> None."""
    if not texto:
        return None
    m = re.search(r"(\d+)\s*GB", str(texto), flags=re.I)
    return int(m.group(1)) if m else None


def derivar_beneficios(detalhes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Deriva campos planos a partir dos labels dos detalhes."""
    out: Dict[str, Any] = {
        "internet_uso_livre": None,
        "bonus_uso_livre": None,
        "internet_redes_sociais": None,
        "whatsapp_ilimitado": False,
        "apps_inclusos": [],
    }

    def coletar_apps(valor: Any) -> None:
        """Qualquer detalhe cujo valor seja um brandGroup contribui com apps,
        independente do label (ex.: 'Bonus extra nos apps', 'WhatsApp ilimitado')."""
        if isinstance(valor, dict) and valor.get("tipo") == "apps":
            out["apps_inclusos"].extend(valor.get("itens") or [])

    for d in detalhes:
        label = (d.get("label") or "").strip().lower()
        valor = d.get("valor")
        eh_texto = not isinstance(valor, dict)

        # 1) apps sempre sao coletados, venham de onde vierem
        coletar_apps(valor)
        for nested in d.get("detalhes_aninhados") or []:
            coletar_apps(nested.get("valor"))

        # 2) campos de franquia so recebem valores textuais (ex.: "30GB")
        if eh_texto and valor:
            if "bônus" in label or "bonus" in label:
                out["bonus_uso_livre"] = valor
            elif "uso livre" in label:
                out["internet_uso_livre"] = valor
            elif "redes sociais" in label or "apps" in label:
                out["internet_redes_sociais"] = valor

        # 3) flag de whatsapp
        if "whatsapp" in label:
            out["whatsapp_ilimitado"] = True

    # dedup preservando ordem
    vistos, apps = set(), []
    for a in out["apps_inclusos"]:
        if a not in vistos:
            vistos.add(a)
            apps.append(a)
    out["apps_inclusos"] = apps
    return out


# =============================================================================
# EXTRACAO
# =============================================================================
def carregar_html(input_file: Optional[str], salvar: bool, stamp: str) -> str:
    if input_file:
        print(f"[1/4] Lendo HTML local: {input_file}")
        log.info("modo offline: lendo HTML local %s", Path(input_file).resolve())
        try:
            texto = Path(input_file).read_text(encoding="utf-8", errors="replace")
        except Exception:
            log.exception("falha ao ler HTML local: %s", input_file)
            raise
        log.info("HTML local lido: %d caracteres", len(texto))
        if "\ufffd" in texto:
            log.warning("HTML local contem caracteres invalidos (U+FFFD) - "
                        "possivel problema de encoding no arquivo salvo")
        return texto

    print(f"[1/4] GET {URL}")
    log.info("GET %s | timeout=40s", URL)
    t0 = time.perf_counter()
    try:
        r = requests.get(URL, headers=HEADERS, timeout=40)
    except requests.exceptions.Timeout:
        log.exception("TIMEOUT na requisicao apos %.1fs: %s",
                      time.perf_counter() - t0, URL)
        raise
    except requests.exceptions.ConnectionError:
        log.exception("ERRO DE CONEXAO (DNS/rede/proxy/SSL) apos %.1fs: %s",
                      time.perf_counter() - t0, URL)
        raise
    except requests.exceptions.RequestException:
        log.exception("ERRO na requisicao: %s", URL)
        raise
    dur = time.perf_counter() - t0

    redirects = " -> ".join(f"{h.status_code}:{h.url}" for h in r.history) or "nenhum"
    log.info("resposta: HTTP %s | %.2fs | %d bytes | url_final=%s | redirects=%s",
             r.status_code, dur, len(r.content), r.url, redirects)
    log.info("headers: content-type=%s | ETag=%s | Age=%s | Cache-Control=%s | "
             "X-Cache=%s | Server=%s",
             r.headers.get("Content-Type"), r.headers.get("ETag"),
             r.headers.get("Age"), r.headers.get("Cache-Control"),
             r.headers.get("X-Cache"), r.headers.get("Server"))
    if r.url.rstrip("/") != URL.rstrip("/"):
        log.warning("URL final diferente da solicitada: %s", r.url)
    if dur > 20:
        log.warning("requisicao lenta: %.1fs (timeout configurado: 40s)", dur)

    try:
        r.raise_for_status()
    except requests.exceptions.HTTPError:
        log.error("HTTP %s em %s | inicio do corpo: %r",
                  r.status_code, r.url, r.text[:500])
        log.exception("raise_for_status falhou")
        raise

    if len(r.content) < 50_000:
        log.warning("resposta pequena (%d bytes): possivel bloqueio/WAF/pagina "
                    "de erro com HTTP 200", len(r.content))
    if "__NEXT_DATA__" not in r.text:
        log.warning("marcador __NEXT_DATA__ ausente no HTML recebido")

    print(f"      HTTP {r.status_code} | {len(r.content)} bytes | "
          f"ETag={r.headers.get('ETag')} | Age={r.headers.get('Age')}")
    if salvar:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        p = OUTPUT_DIR / f"html_bruto_{stamp}.html"
        p.write_text(r.text, encoding="utf-8")
        print(f"      HTML bruto salvo em {p}")
        log.info("HTML bruto salvo em %s", p.resolve())
    return r.text


def extrair_next_data(html_text: str) -> Dict[str, Any]:
    raw = None
    if BeautifulSoup is not None:
        tag = BeautifulSoup(html_text, "html.parser").find("script", id="__NEXT_DATA__")
        if tag is not None:
            raw = tag.string or tag.get_text()
            log.info("__NEXT_DATA__ localizado via BeautifulSoup")
    if raw is None:
        m = re.search(
            r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
            html_text, flags=re.S | re.I,
        )
        if m:
            raw = m.group(1)
            log.info("__NEXT_DATA__ localizado via regex (fallback)")
    if not raw:
        log.error('<script id="__NEXT_DATA__"> nao encontrado no HTML '
                  '(%d caracteres recebidos)', len(html_text))
        raise RuntimeError('Nao encontrei <script id="__NEXT_DATA__"> no HTML')
    log.info("__NEXT_DATA__: %d caracteres", len(raw))
    try:
        return json.loads(ihtml.unescape(raw.strip()))
    except json.JSONDecodeError:
        log.exception("__NEXT_DATA__ nao e JSON valido | inicio: %r", raw[:300])
        raise


def localizar_secao_flex(next_data: Dict[str, Any],
                         secao_alvo: str = SECAO_ALVO) -> Dict[str, Any]:
    """Localiza o card_360 cujo settings.title == secao_alvo."""
    body = (next_data.get("props", {}).get("pageProps", {})
            .get("dynamicComponents", {}).get("body", []))
    achado: Dict[str, Any] = {}
    titulos_card360: List[Any] = []   # apenas para diagnostico no log

    def walk(obj: Any, path: str) -> None:
        if achado:
            return
        if isinstance(obj, dict):
            if obj.get("component") == "card_360" or obj.get("name") == "card_360":
                data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
                st = data.get("settings") if isinstance(data.get("settings"), dict) else {}
                titulos_card360.append(st.get("title"))
                if st.get("title") == secao_alvo:
                    achado.update({
                        "source_path": path,
                        "titulo": st.get("title"),
                        "subtitulo": rich_text(st.get("subtitle")),
                        "cards": [c for c in (data.get("data") or []) if isinstance(c, dict)],
                    })
                    return
            for k, v in obj.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{path}[{i}]")

    if not body:
        log.warning("props.pageProps.dynamicComponents.body vazio ou ausente "
                    "(estrutura do Next.js pode ter mudado)")
    walk(body, "props.pageProps.dynamicComponents.body")
    if not achado:
        log.error('secao "%s" nao encontrada | card_360 vistos: %s',
                  secao_alvo, titulos_card360 or "nenhum")
        raise RuntimeError(f'Secao "{secao_alvo}" nao encontrada no __NEXT_DATA__ '
                           f'(card_360 vistos: {titulos_card360})')
    log.info("secao '%s' encontrada em %s | %d cards",
             achado["titulo"], achado["source_path"], len(achado["cards"]))
    return achado


def _url_de(item: Dict[str, Any]) -> Any:
    url = item.get("url")
    if isinstance(url, dict):
        url = url.get("url") or url.get("cached_url")
    return url


def _botoes_links(action: Dict[str, Any]):
    botoes = [{"label": b.get("label"), "url": _url_de(b), "label_gtm": b.get("labelGTM")}
              for b in (action.get("button") or []) if isinstance(b, dict)]
    links = [{"label": l.get("label"), "url": _url_de(l)}
             for l in (action.get("link") or []) if isinstance(l, dict)]
    return botoes, links


def classificar_modalidade(radio_value: Any) -> Optional[str]:
    """Rotulo curto a partir do texto do botao. So classifica o que o texto diz."""
    if not radio_value:
        return None
    t = str(radio_value).lower()
    if "anual" in t:
        return "anual"
    if "mensal" in t:
        return "mensal"
    return None


def extrair_preco_de(prefix: Any) -> Optional[float]:
    """'De ~R$ 44,90~ por:' -> 44.90 (preco riscado exibido no card)."""
    if not prefix:
        return None
    m = re.search(r"~([^~]+)~", str(prefix))
    return preco_para_float(m.group(1)) if m else None


def normalizar_oferta(card: Dict[str, Any], posicao: int) -> List[Dict[str, Any]]:
    """Converte um card do CMS em 1 oferta por estado do seletor (action).

    Cada action com 'price' = um estado do seletor (radioValue). Campos de
    conteudo (heading, description, detail, chips) vem do card, exceto se a
    propria action trouxer o campo (override, logado)."""
    actions = [a for a in (card.get("actions") or []) if isinstance(a, dict)]
    com_preco = [a for a in actions if isinstance(a.get("price"), dict)]
    if not com_preco:
        log.warning("card[%d] uid=%s sem nenhuma action com price", posicao, card.get("_uid"))
        com_preco = [{}]   # gera 1 registro para nao perder o card; preco fica None

    variantes: List[Dict[str, Any]] = []
    for idx, action in enumerate(com_preco):
        def campo(k: str) -> Any:
            if action.get(k) not in (None, "", [], {}):
                log.info("card[%d] action[%d]: campo '%s' sobrescrito pela action",
                         posicao, idx, k)
                return action.get(k)
            return card.get(k)

        detalhes = [normalize_detail(d) for d in (campo("detail") or [])]
        chips = [rich_text(c.get("children")) for c in (campo("chips") or [])
                 if isinstance(c, dict)]
        chips = [c for c in chips if c]
        nome = rich_text(campo("heading"))
        price = action.get("price") or {}
        preco_txt = price.get("price")
        prefix = price.get("prefix") or None
        botoes, links = _botoes_links(action)
        radio = action.get("radioValue") or None

        variantes.append({
            "posicao": posicao,
            "posicao_seletor": idx,
            "uid_cms": card.get("_uid"),
            "uid_action": action.get("_uid"),
            "nome_oferta": nome,
            "franquia_gb": extrair_gb(nome),
            "descricao": rich_text(campo("description")),
            "modalidade": classificar_modalidade(radio),
            "seletor_rotulo": radio,
            "qtd_estados_seletor": len(com_preco),
            "condicao_preco": action.get("condition") or None,
            "preco_mensal": preco_para_float(preco_txt),
            "preco_texto_original": preco_txt,
            "preco_de": extrair_preco_de(prefix),
            "preco_prefixo_original": prefix,
            "preco_periodo": price.get("period") or None,
            "preco_sufixo": price.get("suffix") or None,
            "chips": chips,
            **derivar_beneficios(detalhes),
            "url_contratacao": botoes[0]["url"] if botoes else None,
            "botoes": botoes,
            "links": links,
            "detalhes": detalhes,
        })
    return variantes


# =============================================================================
# MONTAGEM DO DATASET
# =============================================================================
def montar_registros(ofertas: List[Dict[str, Any]],
                     cidades: List[Dict[str, str]],
                     data_extracao: str,
                     fingerprint: str) -> List[Dict[str, Any]]:
    """Produto cartesiano cidades x ofertas, com rotulos de catalogo."""
    registros: List[Dict[str, Any]] = []
    for cid in cidades:
        for oferta in ofertas:
            registros.append({
                "operadora": OPERADORA,
                "segmento": SEGMENTO,
                "produto": PRODUTO,
                "data_extracao": data_extracao,
                "cidade": cid["cidade"],
                "uf": cid["uf"],
                "ddd": cid["ddd"],
                "regiao": cid.get("regiao"),
                "escopo_oferta": ESCOPO_OFERTA,
                "fingerprint_oferta": fingerprint,
                "url_origem": URL,
                **oferta,
            })
    return registros


COLUNAS_CSV = [
    "operadora", "segmento", "produto", "data_extracao",
    "cidade", "uf", "ddd", "regiao", "escopo_oferta",
    "posicao", "posicao_seletor", "nome_oferta", "franquia_gb", "descricao",
    "modalidade", "seletor_rotulo", "qtd_estados_seletor",
    "condicao_preco", "preco_mensal", "preco_texto_original",
    "preco_de", "preco_prefixo_original",
    "internet_uso_livre", "bonus_uso_livre", "internet_redes_sociais",
    "whatsapp_ilimitado", "apps_inclusos", "chips",
    "url_contratacao", "uid_cms", "uid_action", "fingerprint_oferta", "url_origem",
]


def linha_csv(reg: Dict[str, Any]) -> Dict[str, Any]:
    """Achata listas para o CSV, sem perder informacao."""
    out = {}
    for col in COLUNAS_CSV:
        v = reg.get(col)
        if isinstance(v, list):
            v = " | ".join(str(x) for x in v if x is not None)
        elif isinstance(v, dict):
            v = json.dumps(v, ensure_ascii=False)
        elif isinstance(v, bool):
            v = "sim" if v else "nao"
        out[col] = v
    return out


# =============================================================================
# MAIN
# =============================================================================
def main() -> int:
    ap = argparse.ArgumentParser(
        description="Scraper Claro Flex v2 - oferta x estado do seletor (anual/mensal), "
                    "nacional replicada por cidade")
    ap.add_argument("--input", help="HTML local (pula a requisicao online)")
    ap.add_argument("--cidades", help="JSON com lista de cidades "
                                      "[{cidade, uf, ddd, regiao}]. Default: 27 capitais")
    ap.add_argument("--save-html", action="store_true", help="salva o HTML bruto")
    ap.add_argument("--secao", default=SECAO_ALVO,
                    help=f'titulo do card_360 alvo (default: "{SECAO_ALVO}")')
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    data_extracao = datetime.now().strftime("%Y-%m-%d")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    configurar_log(stamp)
    log_ambiente(args)

    # ---- 1. coleta -----------------------------------------------------------
    log.info("[1/4] COLETA")
    html_text = carregar_html(args.input, args.save_html, stamp)

    # ---- 2. parse ------------------------------------------------------------
    print("[2/4] Extraindo __NEXT_DATA__ e localizando a secao de ofertas")
    log.info("[2/4] PARSE")
    next_data = extrair_next_data(html_text)
    page_props = next_data.get("props", {}).get("pageProps", {})
    cidade_ssr = page_props.get("userCitySegment") or {}
    print(f"      cidade resolvida pelo servidor (GeoIP): "
          f"{cidade_ssr.get('name')}/{cidade_ssr.get('uf')}")
    if cidade_ssr:
        log.info("cidade resolvida no SSR (GeoIP): %s/%s",
                 cidade_ssr.get("name"), cidade_ssr.get("uf"))
    else:
        log.warning("pageProps.userCitySegment ausente: cidade do SSR desconhecida")

    secao = localizar_secao_flex(next_data, args.secao)
    ofertas = [v for i, c in enumerate(secao["cards"]) for v in normalizar_oferta(c, i)]
    print(f"      secao '{secao['titulo']}' -> {len(secao['cards'])} cards x seletor "
          f"= {len(ofertas)} variacoes")
    for o in ofertas:
        de = f" (de R$ {o['preco_de']})" if o.get("preco_de") is not None else ""
        print(f"        - {o['nome_oferta']} [{o['modalidade'] or o['seletor_rotulo']}]: "
              f"R$ {o['preco_mensal']}{de}")
    auditar_ofertas(ofertas)

    if not ofertas:
        print("[ERRO] Nenhuma oferta extraida. Nada foi gravado.")
        log.error("nenhuma oferta extraida da secao '%s'. Nada foi gravado.",
                  secao["titulo"])
        return 1

    fingerprint = hashlib.sha256(
        json.dumps([{k: o[k] for k in ("nome_oferta", "seletor_rotulo", "preco_mensal",
                                        "preco_de", "detalhes")}
                    for o in ofertas], ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:16]
    log.info("fingerprint da oferta: %s", fingerprint)

    # ---- 3. replicacao por cidade -------------------------------------------
    log.info("[3/4] REPLICACAO POR CIDADE")
    if args.cidades:
        try:
            cidades = json.loads(Path(args.cidades).read_text(encoding="utf-8"))
        except Exception:
            log.exception("falha ao carregar arquivo de cidades: %s", args.cidades)
            raise
        print(f"[3/4] Replicando para {len(cidades)} cidades de {args.cidades}")
        log.info("cidades carregadas de %s: %d", Path(args.cidades).resolve(),
                 len(cidades) if isinstance(cidades, list) else -1)
    else:
        cidades = CAPITAIS
        print(f"[3/4] Replicando para as {len(cidades)} capitais")
        log.info("usando lista interna CAPITAIS: %d cidades", len(cidades))
    auditar_cidades(cidades)

    registros = montar_registros(ofertas, cidades, data_extracao, fingerprint)
    print(f"      {len(cidades)} cidades x {len(ofertas)} ofertas = {len(registros)} registros")
    log.info("%d cidades x %d ofertas = %d registros",
             len(cidades), len(ofertas), len(registros))
    auditar_registros(registros, cidades, ofertas)

    # ---- 4. gravacao ---------------------------------------------------------
    log.info("[4/4] GRAVACAO")
    payload = {
        "metadata": {
            "operadora": OPERADORA,
            "segmento": SEGMENTO,
            "produto": PRODUTO,
            "data_extracao": data_extracao,
            "extraido_em": datetime.now().isoformat(timespec="seconds"),
            "url_origem": URL,
            "secao_cms": secao["titulo"],
            "source_path": secao["source_path"],
            "cidade_resolvida_no_ssr": cidade_ssr,
            "escopo_oferta": ESCOPO_OFERTA,
            "fingerprint_oferta": fingerprint,
            "total_cidades": len(cidades),
            "total_cards": len(secao["cards"]),
            "total_ofertas_distintas": len(ofertas),
            "estados_seletor": sorted({str(o.get("seletor_rotulo")) for o in ofertas}),
            "total_registros": len(registros),
            "metodo": ("1 requisicao -> __NEXT_DATA__ -> card_360 -> card.actions[] "
                       "(1 action por estado do seletor) -> replicacao por cidade"),
            "nota_escopo": (
                "Oferta validada como nacional: HTMLs capturados com Fortaleza, "
                "Rio Branco e Sao Paulo selecionados no navegador retornaram "
                "conteudo identico e o mesmo cms-Location-city. A replicacao por "
                "cidade e rotulagem de catalogo, nao variacao observada."
            ),
            "nota_dados": "Campos comerciais extraidos do HTML/JSON. Nada inventado.",
        },
        "ofertas_distintas": ofertas,
        "registros": registros,
    }

    # Nome dos arquivos leva a data de extracao (YYYY-MM-DD), permitindo
    # acumular historico sem sobrescrever execucoes anteriores.
    nome_arquivo = f"{NOME_BASE}_{data_extracao}"

    json_path = OUTPUT_DIR / f"{nome_arquivo}.json"
    if json_path.exists():
        log.warning("JSON do dia ja existia e sera sobrescrito: %s", json_path.resolve())
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                         encoding="utf-8")

    csv_path = OUTPUT_DIR / f"{nome_arquivo}.csv"
    if csv_path.exists():
        log.warning("CSV do dia ja existia e sera sobrescrito: %s", csv_path.resolve())
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUNAS_CSV)
        w.writeheader()
        for reg in registros:
            w.writerow(linha_csv(reg))

    verificar_saidas(json_path, csv_path, len(registros))

    print(f"[4/4] Arquivos gerados")
    print(f"      JSON: {json_path.resolve()}")
    print(f"      CSV : {csv_path.resolve()}")
    print(f"      fingerprint da oferta: {fingerprint}")
    return 0


def _entrypoint() -> int:
    """Envolve main() para registrar qualquer falha fatal no log e
    sempre fechar com um resumo. O comportamento de saida e preservado:
    excecoes continuam sendo propagadas como antes."""
    t0 = time.perf_counter()
    rc: Optional[int] = 1
    try:
        rc = main()
        return rc
    except SystemExit as e:          # ex.: argparse --help / argumento invalido
        rc = e.code if isinstance(e.code, int) else 1
        raise
    except KeyboardInterrupt:
        rc = 130
        log.error("execucao interrompida pelo usuario (Ctrl+C)")
        raise
    except Exception as e:
        rc = 1
        log.exception("FALHA FATAL: %s: %s", type(e).__name__, e)
        raise
    finally:
        log_resumo(rc, time.perf_counter() - t0)


if __name__ == "__main__":
    raise SystemExit(_entrypoint())
