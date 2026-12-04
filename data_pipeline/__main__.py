"""Point d'entrée : ``python -m data_pipeline [--once]``.

- ``--once`` : un seul snapshot (mode utilisé par le CronJob Kubernetes) ;
- sans option : boucle avec un intervalle ``ETL_INTERVAL_SECONDS`` (usage local).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

from data_pipeline.config import Settings
from data_pipeline.pipeline import STATUS_FAILED, default_dependencies, run_once


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - boucle d'exécution
    parser = argparse.ArgumentParser(description="ETL Urban Mobility")
    parser.add_argument("--once", action="store_true", help="exécuter un seul snapshot")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    settings = Settings()
    deps = default_dependencies(settings)

    while True:
        run = run_once(settings, deps)
        if args.once:
            return 1 if run["status"] == STATUS_FAILED else 0
        time.sleep(settings.interval_seconds)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
