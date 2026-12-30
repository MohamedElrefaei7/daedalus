# Daedalus

Daedalus is my attempt at a coding assistant and platform. Each project gets an Obsidian vault of plain markdown notes (goals, decisions, specs, components) that agents read before acting. A cheap model (DeepSeek) does the day-to-day chat and coding in a sandbox, and Claude writes plans from my specs through an mcp server. Nothing they produce lands until I specifically approve it: the notes go through a queue, and plans become binding decisions when I accept them after being informed, and code only reaches my branch when I merge it. The aim is to build projects faster without losing track of why things were decided, and to keep compute costs low through knowledge graphing in order to not run through my subsidized limits with Claude (I'd rather not buy API credits).

## Run it

```sh
git clone https://github.com/MohamedElrefaei7/daedalus.git
cd daedalus
uv sync
uv run daedalus new my-project
uv run python -m daedalus.secrets set deepseek
uv run daedalus ui
```
