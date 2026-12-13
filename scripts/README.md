# Report data scripts

These scripts prepare JSON data for comparing the synthetic profiles and
reviewing their simulation results. Run the commands from the project root
with the `penny-agent` Conda environment active.

Neither script runs a simulation or creates a chart. The report's LaTeX
contains the values used in its charts and table. If the JSON changes, those
values must be reviewed and updated separately.

## Profile comparison

Use [extract_profile_comparison.py](extract_profile_comparison.py) to compare
the **bank histories before the simulation**. For each profile and month, it
calculates income and net bank spending. It also records transaction counts,
the period, source paths and SHA-256 hashes.

Net bank spending includes expenses and deducts refunds. It excludes cash
expenses and bank withdrawals. Amounts in the JSON are in euro cents.

By default, the script reads:

- [profile_A.csv](../simulation/datasets/profiles/profile_A.csv)
- [profile_B.csv](../simulation/datasets/profiles/profile_B.csv)
- [profiles_manifest.json](../simulation/datasets/profiles/profiles_manifest.json),
  which defines the history period, including its start and excluding its end

Run it with the default inputs and output:

```powershell
python scripts/extract_profile_comparison.py
```

The default output is `docs/raw/report/assets/profile_monthly.json`. To choose
different inputs or save the JSON elsewhere, use:

```powershell
python scripts/extract_profile_comparison.py --profile-a simulation/datasets/profiles/profile_A.csv --profile-b simulation/datasets/profiles/profile_B.csv --manifest simulation/datasets/profiles/profiles_manifest.json --output output/profile_monthly.json
```

All four options are optional. The CSVs must contain transactions for accounts
A and B respectively. The output cannot be an input file or be placed inside
`simulation/datasets/`.

## Simulation results

Use [extract_results.py](extract_results.py) after both simulation runs have
finished. It compares recorded question events with the project's
[questions](../simulation/evaluation/llm_questions.json) and
[expected results](../simulation/datasets/references/expected_results.json).

The two run folders are required. Each must contain `config.yml` and
`events.json`, match the requested profile and include all configured days
and the final proactive wake.

```powershell
python scripts/extract_results.py --run-a output/profile_A_90_days --run-b output/profile_B_90_days
```

The default output is `docs/raw/report/assets/results_summary.json`. To save
the result elsewhere, add `--output`:

```powershell
python scripts/extract_results.py --run-a output/profile_A_90_days --run-b output/profile_B_90_days --output output/results_summary.json
```

For each profile, the JSON includes the run and model details, input hashes,
matched and missing questions, response types and these automatic checks:

- Questions where Penny called at least one expected tool.
- Replies containing all expected values.
- Input guardrail decisions matching the expected decision.
- False blocks among questions expected to be allowed.

The tool and guardrail counts concern agent responses. Commitment dialogs are
counted separately. The value check searches for expected text in the reply,
so it cannot establish that the answer is semantically correct. Review the
recorded answers and tool calls as well.

Both scripts replace their output file if it already exists. The results
script reads the run folders without changing them and requires the output
to be outside both folders.
