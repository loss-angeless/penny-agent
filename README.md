# ![Penny Agent | Local personal finance on Telegram. Università della Calabria, Neuro Symbolic AI Course 2026–2027. Loss AngeLess team | Giuseppe Rudi, Lorenzo Bernardini, Luca Scanga and Eugenio Ielpa.](docs/raw/readme/penny-agent.png)

<p align="center">
  <a href="#setup"><strong>Setup</strong></a> &nbsp; · &nbsp;
  <a href="#results"><strong>Results</strong></a> &nbsp; · &nbsp;
  <a href="docs/report.pdf">Report</a> &nbsp; · &nbsp;
  <a href="docs/slide.pdf">Slides</a>
</p>

**Penny Agent** helps you track spending, review bills and set budget alerts in a Telegram chat.
Ask when your next bill is due, or tell Penny to warn you when you reach a spending limit.
Penny runs **Qwen3.5 9B** locally through Ollama and uses [Revoloot](revoloot/README.md),
a mock bank with synthetic accounts and transactions.

Want to explore the project without installing anything? Start with the [examples](#examples-from-the-runs)
or open the [two 90-day experiments](output/README.md).

## How Penny works

The Telegram bot and the simulator use the same financial tools. Some tools query Revoloot
through its local MCP server. Others analyze transactions in Penny’s own SQLite database.

![Telegram and the simulator share services for chat, bills and cash imports. The model uses guardrails and Revoloot. The proactive cycle also reads Penny’s database.](docs/raw/readme/architecture.png)

- **Chat.** A LangGraph workflow calls tools to answer financial questions. Penny checks the
  reply against the tool results and sends it back to the active chat.
- **Files.** Upload a PDF or photo to review the vendor, amount and due date. You can correct
  the fields before confirming. Confirming a bill does not pay it. CSV and JSON files import cash expenses.
- **Scheduled checks.** The proactive cycle runs separately from the chat workflow.
  It gives priority to confirmed reminders, reports and alerts that are due.
  Otherwise, the model can suggest something useful or stay silent. A persistent queue retries
  failed deliveries.

[Architecture overview](docs/diagrams/01_Penny_Project_Overview.md) ·
[Chat and proactive flows](docs/diagrams/04_Agentic_and_Proactive_Loops.md) ·
[Document review](docs/diagrams/06_Document_Ingestion.md)

## Setup

Install Git, [Miniconda](https://www.anaconda.com/docs/getting-started/miniconda/main)
or Anaconda, and [Ollama](https://ollama.com/download). Use a terminal where `conda` is available.
The examples below use PowerShell.

### 1. Create the environment

```powershell
git clone https://github.com/loss-angeless/penny-agent.git
cd penny-agent
conda env create -f environment.yml
conda activate penny-agent
```

[environment.yml](environment.yml) installs Python 3.11, Tesseract and the project dependencies.
Run the remaining commands from the repository root.

<details>
<summary>Already have the penny-agent environment?</summary>

```powershell
conda env update -n penny-agent -f environment.yml
conda activate penny-agent
```

</details>

### 2. Prepare the model and OCR

Start Ollama. If it is not already running, run `ollama serve` in a separate terminal.
In the project terminal, download the configured model and the English and Italian OCR data.

```powershell
ollama pull qwen3.5:9b-q4_K_M
python -m penny.documents.setup_ocr
```

Penny connects to Ollama at `http://localhost:11434`. Tesseract reads scanned bills locally
using the language files in `.tessdata/`.

### 3. Choose a starting point

| I want to… | Start here | Telegram credentials |
| --- | --- | --- |
| Chat with Penny and upload files | [Telegram](#telegram) | Bot token and private chat ID |
| Run a synthetic user scenario | [Simulation](#simulation) | None |
| Check the published numbers | [Results](#results) | None |

### Telegram

1. Send `/newbot` to [BotFather](https://t.me/BotFather) and follow the prompts.
2. If you do not have a `.env` file, copy [.env.example](.env.example) with
   `Copy-Item .env.example .env`. Set `TELEGRAM_BOT_TOKEN` in `.env`. Keep this file private.
3. **Leave Penny stopped.** Send `/start` to your new bot in a private chat, then run
   the command below to find your chat ID.

```powershell
python -m penny.telegram_bot.chat_id
```

If no ID appears, send another message and try again. Set `TELEGRAM_CHAT_ID` in `.env`
to your own ID. Existing environment variables take priority over `.env`.

Start the bot with [config/normal.yml](config/normal.yml).

```powershell
python -m penny --config config/normal.yml
```

Send `/start` again. Enter your name and employment type, then type `Revoloot`.
Penny loads the mock bank history and looks for the latest salary in the past 12 months.
Confirm the amount or enter your monthly income in euros.
Try `/balance` or ask *How much did I spend on groceries this month?*

<details>
<summary>Bot commands, scheduled checks and saved sessions</summary>

| Command | What you can do |
| --- | --- |
| `/menu` · `/help` | See the available commands. |
| `/balance` · `/income` | Check your balance or update your monthly income. |
| `/budget` | Review and approve a budget. |
| `/savings` | Check savings or confirm a deposit or withdrawal. |
| `/commitments` | View, edit or cancel confirmed reminders, reports and alerts. |
| `/proactive` | Change the frequency of scheduled checks or pause them. |

By default, Penny checks at 09:00, 15:00 and 21:00 Rome time. Keep the bot running
to receive messages. Press `Ctrl+C` to stop it. To continue a previous Telegram session,
set `session.resume` in `config/normal.yml` to that session’s folder name under `output/`.

[See the Telegram flow](docs/diagrams/02_Telegram.md)

</details>

### Simulation

The [simulator](docs/diagrams/03_Simulation.md) sends events directly to Penny.
Each simulated day runs **all user and bank events before the scheduled checks**.
Messages, cash imports, PDF uploads and service outages follow the selected scenario.

For a **one-day trial**, generate the synthetic bills and run the first day of Profile A.

```powershell
python -m simulation.generate_documents
python -m simulation.runner --config config/simulation_profile_A.yml --last-day 1
```

For **both 90-day runs**, use the command below. It generates the bills, runs A and B
in sequence, scores the answers and writes `summary.md` and `question_eval.json` in `output/`.

```powershell
python -m simulation.run_all
```

Each run gets a new folder under `output/`. The saved runs took about 1 hour 50 minutes
for A and 1 hour 29 minutes for B. Run time depends on your hardware.

<details>
<summary>Run just one profile for 90 days</summary>

Generate the synthetic PDFs first, then choose one configuration.

```powershell
python -m simulation.generate_documents

# Profile A
python -m penny --config config/simulation_profile_A.yml

# Or Profile B
python -m penny --config config/simulation_profile_B.yml
```

</details>

<details>
<summary>Check OCR on a generated bill</summary>

After generating the PDFs, run this check in the active environment.

```powershell
python -c "from penny.documents.ingestion.extract import extract_text; print(extract_text('simulation/documents/A/A_electricity_bill_2026-11.pdf'))"
```

Look for **Power Demo**, **91,59 EUR** and the due date **22/11/2026** in the Italian text.

</details>

## Results

We ran two independent simulations from **1 December 2026 to 28 February 2027**.
Each covered 90 days. The charts show the **12 months of bank history before the runs**.
Profile A earned €2,000 in 10 of those months. Profile B’s monthly income ranged from €577 to €2,485.

![Monthly income and net bank spending in euros, December 2025 to November 2026. Profile A is the solid blue line and Profile B is the dashed orange line.](docs/raw/readme/profiles.png)

Net bank spending subtracts refunds and excludes cash purchases and withdrawals.

### Automatic checks

**Penny called an expected tool in 24 of 30 cases.** We scored 36 agent replies across
both profiles and excluded five dialogs about setting up reminders, reports or alerts.
Each row counts only questions with reference data for that check.

| Check | A | B | Total |
| --- | ---: | ---: | ---: |
| Expected tool called | 11/14 | 13/16 | **24/30** |
| All expected values in reply | 9/12 | 10/14 | **19/26** |
| Expected input guardrail decision | 16/17 | 17/19 | **33/36** |

The value check looks for text in the reply. A reply can include the right number and still
give the wrong explanation.

<details>
<summary>Recalculate the table and charts without running the model</summary>

With the Conda environment active, run these commands from the repository root.
They write new JSON files under `output/` and leave both saved runs untouched.
You can skip Ollama, OCR and Telegram for this step.

```powershell
python scripts/extract_results.py --run-a output/profile_A_90_days --run-b output/profile_B_90_days --output output/results_summary.json
python scripts/extract_profile_comparison.py --output output/profile_monthly.json
```

The [results script](scripts/extract_results.py) scores recorded replies against the
[test questions](simulation/llm_questions.json) and [reference data](simulation/datasets/expected_results.json).
The [profile script](scripts/extract_profile_comparison.py) reads the original bank histories.

</details>

### Examples from the runs

These exchanges use shorter wording from the slides. The simulator recorded the replies
and deliveries without sending messages through Telegram.

**Profile A · Budget alert** — The morning after the user confirmed a 20% alert,
Penny reported €35 spent out of a €120 transport budget.

![User asks for a warning at 20% of the transport budget. On 3 December at 09:00 Penny reports €35 spent out of €120.](docs/raw/readme/budget-alert.png)

**Profile B · Upcoming bill** — Asked about the next seven days, Penny found a €114.79 gas bill due on 22 February 2027.

![User asks which bills are due in the next week. Penny says the €114.79 gas bill is due on 22 February 2027.](docs/raw/readme/upcoming-bill.png)

### Where Penny made mistakes

The [guardrails](docs/diagrams/05_Guardrails.md) check both the incoming request and the draft answer.
In one case they caught a missing lookup. In another, they misread a follow-up question.

![Input rules or a classifier decide whether the request can proceed. A rejected draft can be revised or retried once with tools. If recovery fails, Penny sends a generic reply.](docs/raw/readme/guardrails.png)

- **Profile A · Missing evidence.** The user asked how much cash they withdrew in December.
  The model skipped the bank lookup. The output check blocked the unsupported answer,
  so the user never got the correct amount of **€200**.
- **Profile B · Lost context.** After a question about January groceries, the user asked
  *“And on leisure in the same month?”* The input guardrail treated it as off-topic.
  Penny missed **€32.80** in January leisure spending.

For the full evidence, read the [Profile A analysis](output/profile_A_90_days/analysis_profile_A_90_days.md)
and [Profile B analysis](output/profile_B_90_days/analysis_profile_B_90_days.md).
The [experiment guide](output/README.md) shows where to find each message, tool call, document and database.
