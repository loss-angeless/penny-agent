# Simulation

The simulator runs one synthetic profile at a time without Telegram. Use
`python -m penny --config config/simulation_profile_A.yml` or the corresponding
Profile B configuration. Generate the PDF inputs first with
`python -m simulation.generation.generate_documents`.

| Folder | Purpose |
| --- | --- |
| `runtime/` | Scenario loading, event processing, simulated decisions and run output. |
| `generation/` | Generators for profiles, bills and scenarios, plus the scenario plan. |
| `evaluation/` | Reference calculations, checks, questions and regression cases. |
| `datasets/profiles/` | Synthetic profiles, bank histories, timelines and their manifest. |
| `datasets/cash/` | Cash expense files and the schedule of uploads. |
| `datasets/documents/` | Document candidates and manifest, plus generated PDFs and labels in `A/` and `B/`. |
| `datasets/references/` | Expected financial results and resolved question references. |
| `scenarios/` | Generated 90-day scenario YAML files. |

The PDF and label folders `datasets/documents/A/` and `B/` are generated
locally and ignored by Git. The candidates and manifest are tracked. Each
generated bill's label contains the expected fields used for evaluation.

To rebuild the generated inputs and scenarios, run these commands from the
repository root. They update tracked datasets and scenario YAML files.

```powershell
python -m simulation.generation.generate_profiles
python -m simulation.generation.generate_documents
python -m simulation.evaluation.reference_outputs
python -m simulation.generation.build_scenarios
```

For saved runs, `python -m simulation.evaluation.check_run output/<run>`
checks scenario behavior. `python -m simulation.evaluation.evaluate_questions
output/<run> --json output/question_eval.json` scores the questions. Automatic
scores need manual review. See [the experiment guide](../output/README.md) for
the two published runs and their original inputs.
