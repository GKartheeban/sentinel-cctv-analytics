"""Entry point: `python -m sentinel --config configs/cameras.yaml`.

Starts the Orchestrator, the parent process of the whole engine.
"""

import argparse
import logging

from sentinel.config.loader import load_config
from sentinel.orchestrator.supervisor import Supervisor


def main() -> None:
    parser = argparse.ArgumentParser(description="Sentinel CCTV analytics engine")
    parser.add_argument("--config", default="configs/cameras.yaml", help="Path to cameras YAML")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(processName)-14s %(name)s: %(message)s",
    )

    config = load_config(args.config)  # fails fast on an invalid config
    Supervisor(config, config_path=args.config).run()


if __name__ == "__main__":
    main()
