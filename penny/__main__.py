"""Start Penny with an explicit YAML configuration."""
import argparse
import sys
import yaml

from penny.core.config import load_config


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start Penny using a YAML configuration.")
    parser.add_argument("--config", required=True, help="Path to a Penny YAML configuration")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)

        # Both modes share the config format, but start different entry points.
        if config["mode"] == "simulation":
            from simulation.runtime.runner import run
        else:
            from penny.telegram_bot.bot import run
        run(args.config)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Penny could not start: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
