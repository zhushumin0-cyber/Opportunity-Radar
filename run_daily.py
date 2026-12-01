"""Entry point suitable for cron or Windows Task Scheduler."""

from radar.collector import collect_github
from radar.config import load_config
from radar.market import collect_market


if __name__ == "__main__":
    config = load_config("config.json")
    github_result = collect_github(config)
    market_result = collect_market(config)
    print(
        f"Collected {github_result['repositories']} repositories and "
        f"{market_result['signals']} new company/product signals"
    )

