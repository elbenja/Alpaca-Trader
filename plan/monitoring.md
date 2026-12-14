# Running and watching the robot

All commands run from the repository folder.

## Start it

```bash
source venv/bin/activate
python3 main.py
```

Check `DRY_RUN` in `config.py` first. While it is `True`, nothing is sent to
Alpaca. Stop the robot with Ctrl+C.

## Watch it

```bash
# Everything, live
tail -f trading_bot.log

# What it would have done in a dry run
grep "DRY RUN" trading_bot.log | tail -20

# Decisions and refusals
grep -E "Head Advisor|skipped|blocked" trading_bot.log | tail -40

# Is it running?
ps aux | grep "[m]ain.py"
```

## Results

```bash
# Latest daily summary (numbers first)
ls summaries/ | grep -v form4 | tail -1

# Today's Form 4 briefing
ls summaries/form4-* | tail -1

# Orders sent, newest last
tail -40 trades.json

# Trade table in a browser
python3 generate_dashboard.py && open dashboard.html
```

## Before changing anything

```bash
venv/bin/python -m pytest -q tests
```
