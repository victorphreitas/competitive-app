#!/usr/bin/env python3
"""Orquestra as coletas de Claro, TIM e Vivo.

Cada scraper roda em um subprocesso no proprio diretorio. Isso preserva os
caminhos relativos e isola falhas entre operadoras sem alterar os scrapers.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / "logs"


@dataclass(frozen=True)
class ScraperJob:
    operadora: str
    segmento: str
    script: Path
    cwd: Path
    args: tuple[str, ...] = ()
    preparacao: Path | None = None
    variante: str | None = None

    @property
    def nome(self) -> str:
        if self.variante:
            return f"{self.operadora}/{self.segmento}/{self.variante}"
        return f"{self.operadora}/{self.segmento}"


@dataclass
class JobResult:
    job: ScraperJob
    returncode: int
    duration: float
    outputs: list[Path]
    offer_count: int | None


def scraper_jobs() -> list[ScraperJob]:
    base = ROOT / "scrapers" / "operadoras"
    claro = base / "claro"
    tim = base / "tim"
    vivo = base / "vivo"
    return [
        ScraperJob("claro", "controle", claro / "claro_controle_scrapper.py", claro,
               ("--input", "capitais_claro_brasil.json", "--output-dir", "output")),
        ScraperJob("claro", "controle", claro / "claro_flex_scraper.py", claro, variante="flex"),
        ScraperJob(
            "claro",
            "pospago",
            claro / "claro_pospago_scraper.py",
            claro,
            ("--input", "pos.html"),
            claro / "baixar_html_claro_pos.py",
        ),
        ScraperJob("claro", "prepago", claro / "claro_pre_scraper.py", claro),
        ScraperJob("tim", "controle", tim / "tim_controle_scraper.py", tim,
                   ("--output-dir", "output")),
        ScraperJob("tim", "controle", tim / "tim_fit_scraper.py", tim,
                   ("--out", "output"), variante="fit"),
        ScraperJob("tim", "pospago", tim / "tim_pos_pago_scrapper.py", tim,
                   ("--output-dir", "output")),
        ScraperJob("tim", "prepago", tim / "tim_pre_scraper.py", tim),
        ScraperJob("vivo", "controle", vivo / "vivo_controle_scrapper.py", vivo),
        ScraperJob("vivo", "controle", vivo / "vivo_lite_scraper.py", vivo, variante="lite"),
        ScraperJob("vivo", "pospago", vivo / "vivo_pospago_scraper.py", vivo),
        ScraperJob("vivo", "prepago", vivo / "vivo_pre_scraper.py", vivo),
    ]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Executa os scrapers das operadoras.")
    parser.add_argument("--operadora", choices=("claro", "tim", "vivo"))
    parser.add_argument("--segmento", choices=("controle", "pospago", "pos-pago", "prepago", "pre-pago"))
    return parser.parse_args()


def normalize_segment(segment: str | None) -> str | None:
    return segment.replace("-", "") if segment else None


def select_jobs(args: argparse.Namespace) -> list[ScraperJob]:
    segment = normalize_segment(args.segmento)
    return [
        job for job in scraper_jobs()
        if (not args.operadora or job.operadora == args.operadora)
        and (not segment or job.segmento == segment)
    ]


def setup_logging() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    logger = logging.getLogger("run_scrapers")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    file_handler = logging.FileHandler(LOG_DIR / f"run_scrapers_{stamp}.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


def output_snapshot(job: ScraperJob) -> set[Path]:
    patterns = {
        "claro_controle_scrapper.py": ("output/claro_controle_*.json", "output/claro_controle_*.csv"),
        "claro_flex_scraper.py": ("output/claro_controle_flex_*.json", "output/claro_controle_flex_*.csv"),
        "claro_pospago_scraper.py": ("output/claro_pos_ofertas_*.json", "output/claro_pos_ofertas_*.csv"),
        "claro_pre_scraper.py": ("output/claro_pre_*.json", "output/claro_pre_*.csv"),
        "tim_controle_scraper.py": ("output/tim_controle_*.json", "output/tim_controle_*.csv"),
        "tim_fit_scraper.py": ("output/tim_controle_fit_*.json", "output/tim_controle_fit_*.csv"),
        "tim_pos_pago_scrapper.py": ("output/tim_pos_pago_*.json", "output/tim_pos_pago_*.csv"),
        "tim_pre_scraper.py": ("output/tim_pre_*.json", "output/tim_pre_*.csv"),
        "vivo_controle_scrapper.py": ("output/vivo_controle_*.json", "output/vivo_controle_*.csv"),
        "vivo_lite_scraper.py": ("output/vivo_controle_lite_*.json", "output/vivo_controle_lite_*.csv"),
        "vivo_pospago_scraper.py": ("output/vivo_pospago_*.json", "output/vivo_pospago_*.csv"),
        "vivo_pre_scraper.py": ("output/vivo_pre_*.json",),
    }
    found: set[Path] = set()
    for pattern in patterns[job.script.name]:
        found.update(path for path in job.cwd.glob(pattern) if path.is_file())
    return found


def json_count(path: Path) -> int | None:
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        for key in ("registros_tratados", "planos", "data", "registros", "ofertas", "dados"):
            value = payload.get(key)
            if isinstance(value, list):
                return len(value)
    return None


def count_offers(outputs: list[Path]) -> int | None:
    counts = [count for path in outputs if path.suffix == ".json" for count in [json_count(path)] if count is not None]
    return sum(counts) if counts else None


def run_process(command: list[str], job: ScraperJob, logger: logging.Logger, etapa: str) -> int:
    logger.info("Iniciando %s (%s): %s", job.nome, etapa, " ".join(command))
    try:
        process = subprocess.Popen(
            command,
            cwd=job.cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        assert process.stdout is not None
        for line in process.stdout:
            logger.info("[%s] %s", job.nome, line.rstrip())
        return process.wait()
    except OSError as exc:
        logger.exception("Nao foi possivel iniciar %s (%s): %s", job.nome, etapa, exc)
        return 1


def run_job(job: ScraperJob, logger: logging.Logger) -> JobResult:
    before = output_snapshot(job)
    started_at = time.time()
    started = time.monotonic()

    returncode = 0
    if job.preparacao:
        preparation_command = [sys.executable, str(job.preparacao)]
        returncode = run_process(preparation_command, job, logger, "download do HTML")
        html_path = job.cwd / "pos.html"
        if returncode != 0:
            logger.error(
                "%s: download do HTML falhou (codigo %d); parser nao sera executado",
                job.nome,
                returncode,
            )
        elif not html_path.is_file() or html_path.stat().st_size == 0:
            logger.error(
                "%s: download terminou sem um pos.html valido em %s; parser nao sera executado",
                job.nome,
                html_path,
            )
            returncode = 1
        elif html_path.stat().st_mtime < started_at:
            logger.error(
                "%s: pos.html nao foi atualizado nesta execucao; parser nao sera executado",
                job.nome,
            )
            returncode = 1
        else:
            logger.info("%s: pos.html baixado e validado (%d bytes)", job.nome, html_path.stat().st_size)

    if returncode == 0:
        command = [sys.executable, str(job.script), *job.args]
        returncode = run_process(command, job, logger, "scraper")

    duration = time.monotonic() - started
    outputs = sorted(
        path for path in output_snapshot(job)
        if path not in before or path.stat().st_mtime >= started_at
    )
    offer_count = count_offers(outputs)
    level = logging.INFO if returncode == 0 else logging.ERROR
    logger.log(level, "%s terminou com codigo %d em %.1fs", job.nome, returncode, duration)
    return JobResult(job, returncode, duration, outputs, offer_count)


def print_summary(results: list[JobResult], logger: logging.Logger) -> None:
    logger.info("SUMARIO FINAL")
    logger.info("%-22s %-10s %8s %s", "SCRAPER", "STATUS", "OFERTAS", "OUTPUTS")
    for result in results:
        status = "SUCESSO" if result.returncode == 0 else f"FALHA({result.returncode})"
        offers = str(result.offer_count) if result.offer_count is not None else "-"
        outputs = ", ".join(str(path.relative_to(ROOT)) for path in result.outputs) or "nenhum novo"
        logger.info("%-22s %-10s %8s %s", result.job.nome, status, offers, outputs)


def main() -> int:
    args = parse_args()
    logger = setup_logging()
    jobs = select_jobs(args)
    if not jobs:
        logger.error("Nenhum scraper corresponde aos filtros informados")
        return 2

    logger.info("Executando %d scraper(s) sequencialmente", len(jobs))
    results = [run_job(job, logger) for job in jobs]
    print_summary(results, logger)
    return 1 if any(result.returncode != 0 for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
