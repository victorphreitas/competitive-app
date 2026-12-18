"""
exportar_ofertas.py
-------------------
Projeto: competitive-app (scrapers de OFERTAS de Claro, TIM e Vivo).

Audita os outputs em scrapers/operadoras/<operadora>/output/ e gera, na RAIZ
do projeto:

    CSV/<operadora>/*.csv          (ou CSV/<operadora>/<segmento>/ com --por-segmento)
    JSON/<operadora>/*.json

Regras (mesmas do exportar_outputs_v2, com ajustes para ofertas):
- Os originais nunca sao alterados (copia/leitura apenas).
- Arquivos de ERRO do scraper (ex.: claro_controle_erros_AAAA-MM-DD.json) NAO
  sao exportados como dado; viram um resumo de saude no relatorio.
- Pastas logs/, __pycache__/, venv/ e arquivos .html de debug sao ignorados.
- Coleta sem CSV original ganha CSV DERIVADO (xlsx de mesmo nome > json),
  tudo lido como texto, marcado no _manifest.csv.
- So recria CSV/ e JSON/ se foram criadas por este script (marcador).

Uso (na raiz do competitive-app):
    python exportar_ofertas.py --dry-run
    python exportar_ofertas.py
    python exportar_ofertas.py --por-segmento     # subpasta por segmento
Requer pandas + openpyxl SO se precisar derivar CSV (pip install pandas openpyxl).
"""

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "scrapers" / "operadoras"
OPERADORAS = ("claro", "tim", "vivo")
DESTINOS = {".csv": ROOT / "CSV", ".json": ROOT / "JSON"}
MARCADOR = ".gerado_por_exportar_ofertas"

PASTAS_IGNORADAS = {"logs", "__pycache__", "venv", ".venv", "node_modules", ".git"}
PADROES_SENSIVEIS = re.compile(
    r"(session|storage_state|cookie|credential|secret|token|config|auth)", re.I)
RE_ERRO = re.compile(r"erro", re.I)
RE_DATA = re.compile(r"(\d{4}-\d{2}-\d{2})")
RE_UF = re.compile(r"^[A-Z]{2}$")
DIAS_PARADO = 14  # segmento sem coleta ha mais que isso (vs coleta mais recente) -> alerta


# ---------------------------------------------------------------- utilitarios
def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def ler_texto(path: Path):
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=enc), enc
        except UnicodeDecodeError:
            continue
    return None, None


def extrair_registros(dado):
    """Retorna (lista_de_registros, aviso). Trata lista, {chave: lista} e {UF: lista}."""
    if isinstance(dado, list):
        return dado, None
    if not isinstance(dado, dict):
        return None, None
    listas = {k: v for k, v in dado.items() if isinstance(v, list)}
    if not listas:
        return None, None
    # estrutura por UF: {"SP": [...], "RJ": [...]} -> concatena marcando a UF
    if len(listas) > 1 and all(RE_UF.match(str(k)) for k in listas):
        regs = []
        for uf, itens in listas.items():
            for r in itens:
                regs.append({"_uf_chave": uf, **r} if isinstance(r, dict)
                            else {"_uf_chave": uf, "valor": r})
        return regs, None
    chave = max(listas, key=lambda k: len(listas[k]))
    aviso = None
    if len(listas) > 1:
        outras = [k for k in listas if k != chave]
        aviso = f"JSON tem varias listas; usada '{chave}', ignoradas {outras}"
    return listas[chave], aviso


def perfil(path: Path, ext: str):
    """Retorna dict com registros, colunas, encoding, separador, erro, aviso."""
    texto, enc = ler_texto(path)
    p = {"registros": None, "colunas": [], "encoding": enc, "separador": "",
         "erro": None, "aviso": None}
    if texto is None:
        p["erro"] = "encoding ilegivel"
        return p
    if not texto.strip():
        p["registros"], p["erro"] = 0, "arquivo vazio"
        return p
    if ext == ".csv":
        try:
            sep = csv.Sniffer().sniff(texto[:5000], delimiters=",;\t|").delimiter
        except csv.Error:
            sep = ","
        linhas = list(csv.reader(texto.splitlines(), delimiter=sep))
        p["separador"] = sep
        p["colunas"] = [c.strip() for c in linhas[0]] if linhas else []
        p["registros"] = sum(1 for l in linhas[1:] if any(c.strip() for c in l))
        return p
    try:
        dado = json.loads(texto)
    except json.JSONDecodeError as e:
        p["erro"] = f"JSON invalido ({e.msg}, linha {e.lineno})"
        return p
    regs, p["aviso"] = extrair_registros(dado)
    if regs is None:
        p["registros"] = 1
        p["colunas"] = sorted(dado.keys()) if isinstance(dado, dict) else []
        return p
    chaves = set()
    for r in regs[:1000]:
        if isinstance(r, dict):
            chaves.update(r.keys())
    p["registros"], p["colunas"] = len(regs), sorted(chaves)
    return p


def segmento_de(op: str, stem: str) -> str:
    s = stem.lower()
    if s.startswith(op + "_"):
        s = s[len(op) + 1:]
    s = RE_DATA.split(s)[0]          # tudo antes da data
    s = s.strip("_- ")
    return s or "(sem segmento)"


# ---------------------------------------------------------------- inventario
def inventariar():
    dados, erros, sensiveis, outros = [], [], [], defaultdict(int)
    xlsx = {}
    faltando = [op for op in OPERADORAS if not (BASE / op).is_dir()]
    for op in OPERADORAS:
        pasta = BASE / op
        if not pasta.is_dir():
            continue
        for arq in pasta.rglob("*"):
            if not arq.is_file():
                continue
            if any(p.lower() in PASTAS_IGNORADAS for p in arq.relative_to(pasta).parts[:-1]):
                continue
            ext = arq.suffix.lower()
            if ext in (".py", ".pyc", ".md", ".txt", ".gitkeep", ""):
                continue
            if ext in (".xlsx", ".xls"):
                if not arq.name.startswith("~$"):
                    xlsx[(op, arq.parent, arq.stem.lower())] = arq
                continue
            if ext not in DESTINOS:
                outros[ext] += 1
                continue
            if PADROES_SENSIVEIS.search(arq.name):
                sensiveis.append(arq.relative_to(ROOT))
                continue
            m = RE_DATA.search(arq.name)
            it = {"operadora": op, "origem": arq, "ext": ext, "tipo": "original",
                  "segmento": segmento_de(op, arq.stem),
                  "data_coleta": m.group(1) if m else "", "alertas": []}
            (erros if RE_ERRO.search(arq.stem) else dados).append(it)
    return dados, erros, sensiveis, outros, xlsx, faltando


def planejar_derivados(dados, xlsx):
    chave = lambda i: (i["operadora"], i["origem"].parent, i["origem"].stem.lower())
    tem_csv = {chave(i) for i in dados if i["ext"] == ".csv"}
    jsons = {chave(i): i for i in dados if i["ext"] == ".json"}
    derivados, usados = [], set()
    for k, arq in sorted(xlsx.items(), key=lambda kv: str(kv[1])):
        if k in tem_csv or RE_ERRO.search(arq.stem):
            continue
        derivados.append(novo_derivado(k[0], arq, "derivado_xlsx", jsons.get(k)))
        usados.add(k)
    for k, j in sorted(jsons.items(), key=lambda kv: str(kv[1]["origem"])):
        if k not in tem_csv and k not in usados:
            derivados.append(novo_derivado(k[0], j["origem"], "derivado_json", j))
    return derivados


def novo_derivado(op, origem, tipo, par_json):
    m = RE_DATA.search(origem.name)
    return {"operadora": op, "origem": origem, "ext": ".csv", "tipo": tipo,
            "segmento": segmento_de(op, origem.stem), "par_json": par_json,
            "data_coleta": m.group(1) if m else "", "alertas": []}


# ---------------------------------------------------------------- conversao
def para_dataframe(it):
    try:
        import pandas as pd
    except ImportError as e:
        raise RuntimeError("pandas nao instalado (pip install pandas openpyxl)") from e
    if it["tipo"] == "derivado_xlsx":
        abas = pd.read_excel(it["origem"], sheet_name=None, dtype=str, engine="openpyxl")
        nome = next(iter(abas))
        if len(abas) > 1:
            it["alertas"].append(f"xlsx tem {len(abas)} abas; usada so a 1a ('{nome}')")
        return abas[nome].dropna(how="all")
    texto, _ = ler_texto(it["origem"])
    regs, aviso = extrair_registros(json.loads(texto))
    if regs is None:
        raise ValueError("JSON sem lista de registros")
    if aviso:
        it["alertas"].append(aviso)
    # listas internas (beneficios, apps...) viram texto JSON: 1 linha = 1 oferta
    regs = [{k: (json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v)
             for k, v in r.items()} if isinstance(r, dict) else {"valor": r}
            for r in regs]
    return pd.json_normalize(regs, sep=".").astype("string").dropna(how="all")


# ---------------------------------------------------------------- auditoria
def auditar(dados, derivados):
    for it in dados:
        p = perfil(it["origem"], it["ext"])
        it.update(registros=p["registros"], colunas=p["colunas"], encoding=p["encoding"],
                  separador=p["separador"], md5=md5(it["origem"]))
        if p["erro"]:
            it["alertas"].append(f"ERRO: {p['erro']}")
        if p["aviso"]:
            it["alertas"].append(p["aviso"])
        if p["encoding"] in ("cp1252", "latin-1"):
            it["alertas"].append(f"encoding {p['encoding']} (nao UTF-8)")
        checar_nome(it)

    # duplicados exatos: so entre ORIGINAIS (evita alerta repetido nos derivados)
    por_md5 = defaultdict(list)
    for it in dados:
        por_md5[(it["operadora"], it["ext"], it["md5"])].append(it)
    for grupo in por_md5.values():
        if len(grupo) > 1:
            nomes = ", ".join(sorted(g["origem"].name for g in grupo))
            for g in grupo:
                g["alertas"].append(f"conteudo identico a: {nomes}")

    # paridade CSV x JSON da mesma coleta (originais)
    pares = defaultdict(dict)
    for it in dados:
        pares[(it["operadora"], it["origem"].parent, it["origem"].stem.lower())][it["ext"]] = it
    for p in pares.values():
        c, j = p.get(".csv"), p.get(".json")
        if c and j and None not in (c["registros"], j["registros"]) \
                and c["registros"] != j["registros"]:
            msg = f"CSV tem {c['registros']} linhas e JSON tem {j['registros']} registros"
            c["alertas"].append(msg)
            j["alertas"].append(msg)

    for it in derivados:
        it.update(encoding="utf-8", separador=",", md5=md5(it["origem"]),
                  registros=None, colunas=[])
        checar_nome(it)


def checar_nome(it):
    if not it["data_coleta"]:
        it["alertas"].append("sem data no nome (snapshot/legado?)")
    if not it["origem"].name.lower().startswith(it["operadora"] + "_"):
        it["alertas"].append("nome nao comeca com a operadora da pasta")


def auditar_series(todos):
    """Esquema e volume por (operadora, segmento, extensao), uma unica vez."""
    grupos = defaultdict(list)
    for it in todos:
        if it["registros"] is not None:
            grupos[(it["operadora"], it["segmento"], it["ext"])].append(it)
    for grupo in grupos.values():
        esquemas = defaultdict(int)
        for it in grupo:
            if it["colunas"]:
                esquemas[frozenset(it["colunas"])] += 1
        if len(esquemas) > 1:
            base = max(esquemas, key=esquemas.get)
            for it in grupo:
                cols = set(it["colunas"])
                if cols and cols != base:
                    it["alertas"].append(f"esquema diferente do usual (faltam "
                                         f"{sorted(base - cols)}, extras {sorted(cols - base)})")
        datados = sorted((i for i in grupo if i["data_coleta"] and i["registros"]),
                         key=lambda i: i["data_coleta"])
        for ant, atu in zip(datados, datados[1:]):
            if atu["registros"] < 0.7 * ant["registros"]:
                atu["alertas"].append(f"queda de volume: {ant['registros']} -> "
                                      f"{atu['registros']} vs {ant['data_coleta']}")


# ---------------------------------------------------------------- exportacao
def preparar_destino(pasta: Path):
    if pasta.exists():
        if not (pasta / MARCADOR).exists():
            sys.exit(f"[ABORTADO] {pasta.name}/ ja existe e nao foi criada por este script.")
        shutil.rmtree(pasta)
    pasta.mkdir()
    (pasta / MARCADOR).write_text("pasta gerada automaticamente - pode ser recriada\n")


def caminho_destino(it, usados, por_segmento):
    pasta = DESTINOS[it["ext"]] / it["operadora"]
    if por_segmento:
        pasta = pasta / it["segmento"].replace(" ", "_")
    nome = it["origem"].stem + it["ext"]
    if (pasta, nome.lower()) in usados:
        nome = f"{it['origem'].parent.name}__{nome}"
    usados.add((pasta, nome.lower()))
    return pasta / nome


def processar(dados, derivados, escrever, por_segmento):
    if escrever:
        for pasta in DESTINOS.values():
            preparar_destino(pasta)
    usados = set()
    for it in sorted(dados, key=lambda i: str(i["origem"])):
        it["destino"] = caminho_destino(it, usados, por_segmento)
        if escrever:
            it["destino"].parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(it["origem"], it["destino"])
            if md5(it["destino"]) != it["md5"]:
                it["alertas"].append("ERRO: MD5 da copia difere do original")
    for it in derivados:
        it["destino"] = caminho_destino(it, usados, por_segmento)
        try:
            df = para_dataframe(it)
            it["registros"], it["colunas"] = len(df), [str(c) for c in df.columns]
            if escrever:
                it["destino"].parent.mkdir(parents=True, exist_ok=True)
                df.to_csv(it["destino"], index=False, encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            it["alertas"].append(f"ERRO: falha ao converter ({type(e).__name__}: {e})")
            continue
        par = it.get("par_json")
        if par and par.get("registros") is not None and it["registros"] != par["registros"]:
            it["alertas"].append(f"CSV derivado tem {it['registros']} linhas e o JSON "
                                 f"da coleta tem {par['registros']}")


def escrever_manifests(todos):
    por_ext = defaultdict(list)
    for it in sorted(todos, key=lambda i: str(i["destino"])):
        if it["ext"] == ".csv" and it["tipo"] != "original" and status(it) == "ERRO":
            continue  # derivado que falhou nao existe no disco
        por_ext[it["ext"]].append({
            "operadora": it["operadora"], "segmento": it["segmento"],
            "data_coleta": it["data_coleta"],
            "arquivo": it["destino"].relative_to(ROOT).as_posix(),
            "tipo": it["tipo"], "origem": it["origem"].relative_to(ROOT).as_posix(),
            "registros": "" if it["registros"] is None else it["registros"],
            "n_colunas": len(it["colunas"]), "colunas": "|".join(map(str, it["colunas"])),
            "encoding": it["encoding"] or "", "separador": it["separador"],
            "md5_origem": it["md5"], "status": status(it),
            "alertas": " ; ".join(it["alertas"]),
        })
    for ext, linhas in por_ext.items():
        with (DESTINOS[ext] / "_manifest.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(linhas[0].keys()))
            w.writeheader()
            w.writerows(linhas)


def status(it):
    if any(a.startswith("ERRO") for a in it["alertas"]):
        return "ERRO"
    return "ALERTA" if it["alertas"] else "OK"


# ---------------------------------------------------------------- relatorio
def relatorio(todos, erros, sensiveis, outros, n_xlsx, faltando):
    print("\n" + "=" * 84)
    print("AUDITORIA DOS OUTPUTS DOS SCRAPERS DE OFERTAS")
    print("=" * 84)
    print(f"Base: {BASE.relative_to(ROOT)}")
    for op in faltando:
        print(f"[ERRO] pasta da operadora '{op}' nao encontrada em {BASE.relative_to(ROOT)}")

    print("\nCOBERTURA  (o=original  d=derivado  -=falta)")
    print(f"  {'operadora':<8} | {'segmento':<22} | {'data':<11} | csv | json")
    cob = defaultdict(dict)
    for it in todos:
        cob[(it["operadora"], it["segmento"], it["data_coleta"] or "(sem data)")][it["ext"]] = \
            "o" if it["tipo"] == "original" else "d"
    for (op, seg, dt), e in sorted(cob.items()):
        print(f"  {op:<8} | {seg[:22]:<22} | {dt:<11} |  {e.get('.csv', '-')}  |  "
              f"{e.get('.json', '-')}")

    # saude: segmento que parou de ser coletado
    datas = [it["data_coleta"] for it in todos if it["data_coleta"]]
    print("\nSAUDE DOS SCRAPERS")
    if datas:
        mais_recente = max(datas)
        ultima = defaultdict(str)
        for it in todos:
            k = (it["operadora"], it["segmento"])
            ultima[k] = max(ultima[k], it["data_coleta"])
        ref = date.fromisoformat(mais_recente)
        print(f"  Coleta mais recente no projeto: {mais_recente}")
        for (op, seg), ult in sorted(ultima.items()):
            if not ult:
                continue
            atraso = (ref - date.fromisoformat(ult)).days
            marca = "  <-- possivel scraper parado" if atraso > DIAS_PARADO else ""
            print(f"  {op:<8} {seg[:28]:<28} ultima coleta {ult} ({atraso} dias){marca}")
    if erros:
        print("\n  Arquivos de ERRO do scraper (nao exportados) - registros de erro por coleta:")
        for it in sorted(erros, key=lambda i: (i["operadora"], i["segmento"], i["data_coleta"])):
            p = perfil(it["origem"], it["ext"])
            n = p["registros"] if p["registros"] is not None else f"? ({p['erro']})"
            print(f"    {it['operadora']:<8} {it['segmento'][:26]:<26} "
                  f"{it['data_coleta'] or '(sem data)':<11} {n}")

    print("\nARQUIVOS")
    for it in sorted(todos, key=lambda i: str(i["destino"])):
        reg = it["registros"] if it["registros"] is not None else "?"
        tag = "" if it["tipo"] == "original" else f" <- {it['origem'].name}"
        print(f"  [{status(it):<6}] {it['destino'].relative_to(ROOT).as_posix():<58} "
              f"{reg:>6} reg{tag}")
        for a in it["alertas"]:
            print(f"           -> {a}")

    tot = defaultdict(int)
    for it in todos:
        tot[status(it)] += 1
    n_o = sum(1 for i in todos if i["ext"] == ".csv" and i["tipo"] == "original")
    n_d = sum(1 for i in todos if i["ext"] == ".csv" and i["tipo"] != "original")
    print("\nRESUMO")
    print(f"  CSV: {n_o} originais + {n_d} derivados | "
          f"JSON: {sum(1 for i in todos if i['ext'] == '.json')} | "
          f"OK: {tot['OK']} | ALERTA: {tot['ALERTA']} | ERRO: {tot['ERRO']}")
    print(f"  Arquivos de erro do scraper (fora da exportacao): {len(erros)}")
    print(f"  .xlsx encontrados: {n_xlsx} (so usados como fonte de CSV quando faltava CSV)")
    if outros:
        print("  Outros ignorados: " + ", ".join(f"{n} {e}" for e, n in sorted(outros.items())))
    if sensiveis:
        print("  Ignorados por parecerem config/sessao/credencial (CONFIRA):")
        for s in sensiveis:
            print(f"    - {s}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="So audita, nao cria pastas.")
    ap.add_argument("--por-segmento", action="store_true",
                    help="Cria subpasta por segmento dentro de cada operadora.")
    args = ap.parse_args()

    if not BASE.is_dir():
        sys.exit(f"Pasta {BASE} nao encontrada. Rode o script na raiz do competitive-app.")
    dados, erros, sensiveis, outros, xlsx, faltando = inventariar()
    if not dados and not xlsx:
        sys.exit("Nenhum .csv/.json/.xlsx de ofertas encontrado.")
    derivados = planejar_derivados(dados, xlsx)
    auditar(dados, derivados)
    processar(dados, derivados, escrever=not args.dry_run, por_segmento=args.por_segmento)
    todos = dados + derivados
    auditar_series(todos)
    if not args.dry_run:
        escrever_manifests(todos)
    relatorio(todos, erros, sensiveis, outros, len(xlsx), faltando)
    if args.dry_run:
        print("\n[DRY-RUN] Nada foi criado. Rode sem --dry-run para gerar CSV/ e JSON/.")


if __name__ == "__main__":
    main()
