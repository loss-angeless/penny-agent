# Penny Agent

Penny is a personal finance assistant in development. It uses a Telegram bot, a local language model and [Revoloot](revoloot/README.md), a fictional mock bank. You can also run scenarios with synthetic financial data.

## Setup

Install Anaconda or Miniconda, open a terminal, and go to the project folder. Create and activate the environment, then install Penny:

```powershell
conda create -n penny-agent python=3.11
conda activate penny-agent
python -m pip install -e .
```

Install and start Ollama separately. Download the model named in the YAML configuration, for example:

```powershell
ollama pull qwen3.5:2b
```

Natural-language messages use the configured local model and read-only bank tools. Financial analysis and document extraction are still in development.

## Telegram setup

1. Open Telegram and talk to [BotFather](https://t.me/BotFather). Send `/newbot`, follow the instructions and keep the bot token private.
2. In your project folder, copy `.env.example` to `.env`. Open `.env` and put the token after `TELEGRAM_BOT_TOKEN=`. Do not share or commit this file.
3. Open a private chat with your new bot and send `/start`. Keep Penny stopped while obtaining the chat ID.
4. From the project folder, run this command to print the IDs of private chats with pending messages. Use the ID of your own chat:

```powershell
python -m penny.telegram_bot.chat_id
```

If no ID appears, send another message to the bot and run the command again. Put your ID after `TELEGRAM_CHAT_ID=` in `.env`. Penny also accepts variables set in your environment; those take priority over `.env`.

Start the bot:

```powershell
python -m penny --config config/normal.yml
```

Send `/start` in the same private chat and follow the setup wizard. Choose Revoloot to create a fictional bank from the dataset paths in `config/normal.yml`, or upload a CSV in Penny's transaction format. Stop the bot with `Ctrl+C`.

After setup, use `/checkin` to enable or pause proactive checks and set a weekly limit. The scheduler starts with the bot and checks at 09:00 Europe/Rome by default; change `proactive.daily_time` in `config/normal.yml` if needed. No financial or document event providers are connected yet, so it will not invent or send reports. Each new session starts with check-ins disabled. To keep an existing session, set `session.resume` to its folder name in `output/`.

## Simulation setup

Run a simulation without Telegram credentials:

```powershell
python -m penny --config config/simulation.yml
```

The default uses synthetic profile A. To try profile B, run:

```powershell
python -m penny --config config/simulation_profile_B.yml
```

Each simulation creates a new folder in `output/`. Adjust the simulation settings in the YAML files.
