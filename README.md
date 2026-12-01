# Opportunity Radar

Opportunity Radar is a local tool for discovering emerging open-source projects, following developments in AI and developer tools, and researching AI startup job opportunities.

- **Discover emerging GitHub projects.** Search recently created repositories using your own keywords. Compare projects by star growth, age, and recent activity. Seven- and 30-day star trends use daily snapshots collected by the app.
- **Track companies and products.** Browse company and product signals from sources such as Hacker News and GDELT, with timelines and links to the original sources.
- **Research AI startup roles.** Explore roles in Shenzhen and remote opportunities open to candidates in China. Filter by funding stage and strength of hiring evidence, then review company profiles, funding details, job links, and verification dates.

The app uses the Python standard library and stores its data locally in SQLite. It offers a Windows desktop app and a local web dashboard.

## Quick start

Use Python 3.11 or later. No third-party Python packages are required. From the repository root, run the following to try the web dashboard with offline demo data:

```sh
python -m radar seed-demo
python -m radar serve
```

Open <http://127.0.0.1:8787>. To collect live data, run `python -m radar collect-all`. The first run creates a local configuration from `config.example.json` if needed. On Windows, run `python -m radar.desktop` to open the desktop app. The desktop app refreshes live sources on startup.

See the [Chinese guide](README.zh-CN.md) for detailed configuration, data sources, and usage.
