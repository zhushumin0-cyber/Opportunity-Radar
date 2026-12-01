from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .collector import collect_github
from .career import seed_career_data
from .config import load_config
from .db import init_db
from .demo import seed_demo
from .market import collect_market
from .web import serve


def main() -> None:
    parser = argparse.ArgumentParser(description="AI and developer-tools opportunity radar")
    parser.add_argument(
        "command",
        choices=["init-db", "collect", "collect-market", "collect-all", "serve", "seed-demo"],
    )
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    if not Path(args.config).exists() and Path("config.example.json").exists():
        shutil.copyfile("config.example.json", args.config)
        print(f"Created {args.config} from config.example.json")
    config = load_config(args.config)

    if args.command == "init-db":
        init_db(config.database_path)
        seed_career_data(config.database_path)
        print(f"Initialized {config.database_path}")
    elif args.command == "collect":
        print(json.dumps(collect_github(config), ensure_ascii=False))
    elif args.command == "collect-market":
        print(json.dumps(collect_market(config), ensure_ascii=False))
    elif args.command == "collect-all":
        result = {"github": collect_github(config), "market": collect_market(config)}
        print(json.dumps(result, ensure_ascii=False))
    elif args.command == "seed-demo":
        print(f"Seeded {seed_demo(config)} demo repositories")
    elif args.command == "serve":
        serve(config)


if __name__ == "__main__":
    main()

