import argparse
import getpass
import json
import sys
from subprocess import SubprocessError

from pydantic import ValidationError

from .config import KEY_NAMES, app_root
from .config_manager import ConfigManager
from .engine import run_file, run_research

EXIT_CODES = {"success": 0, "partial": 2, "failed": 1, "cancelled": 130}


def shared_options(parser):
    parser.add_argument("--config", default=argparse.SUPPRESS, help="Path to an alternate dotenv file")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Machine-readable stdout")
    parser.add_argument("--output-dir", default=argparse.SUPPRESS)
    parser.add_argument("--mock", action="store_true", default=argparse.SUPPRESS)


class ResearchParser(argparse.ArgumentParser):
    machine = False

    def error(self, message):
        if self.machine:
            show({"status": "failed", "errors": [{"code": "input_error",
                  "message": "Invalid command or options. See x2-research --help."}]}, True)
            self.exit(1)
        super().error(message)


def parser(machine=False):
    common = argparse.ArgumentParser(add_help=False)
    shared_options(common)
    cli = ResearchParser(prog="x2-research", parents=[common])
    cli.machine = machine
    commands = cli.add_subparsers(dest="command")

    def add(name):
        command = commands.add_parser(name, parents=[common])
        command.machine = machine
        return command

    add("menu")
    run = add("run")
    run.add_argument("input", nargs="?")
    search = add("search")
    search.add_argument("question")
    search.add_argument("--rounds", type=int, default=3)
    search.add_argument("--max-calls", type=int, default=45)
    search.add_argument("--use-vane", action="store_true")
    search.add_argument("--allow", dest="allowed_domains", action="append", default=[])
    search.add_argument("--block", dest="blocked_domains", action="append", default=[])
    business = add("business")
    business.add_argument("--goal", help="Enable adaptive Sales Agent research")
    business.add_argument("--rounds", default=3, type=int)
    business.add_argument("--max-calls", default=45, type=int)
    business.add_argument("--country", default="JP")
    business.add_argument("--industry", default="FPV drone")
    business.add_argument("--business-type", choices=["all", "dealer", "distributor", "agent", "wholesaler", "retailer"], default="all")
    business.add_argument("--find-email", action=argparse.BooleanOptionalAction, default=True)
    business.add_argument("--verify-email", action=argparse.BooleanOptionalAction, default=True)
    content = add("content")
    content.add_argument("--topic", default="FPV drone")
    content.add_argument("--platform", choices=["youtube", "web", "all"], default="youtube")
    content.add_argument("--days", type=int, choices=[7, 30, 90], default=30)
    content.add_argument("--content-type", default="all", choices=["all", "long_video", "short_video", "article", "discussion"])
    content.add_argument("--analyze-top", type=int, default=3)
    for command in (business, content):
        command.add_argument("--limit", type=int, default=10)
        command.add_argument("--notes", default="")
        command.add_argument("--only-new", action="store_true", help="Skip records already exported for this collection")

    doctor = add("doctor")
    doctor.add_argument("--test", nargs="?", const="all", choices=["all", *KEY_NAMES])
    config = add("config")
    config.add_argument("action", choices=["status", "set", "delete", "all", "test", "models"], nargs="?")
    config.add_argument("service", choices=["all", *KEY_NAMES], nargs="?")
    config.add_argument("--text-model")
    config.add_argument("--video-model")
    config.add_argument("--deepseek-model")
    return cli


def show(data, machine):
    print(json.dumps(data, ensure_ascii=machine, indent=None if machine else 2))


def input_error(exc):
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'input'}: {error['type']}"
            for error in exc.errors(include_input=False, include_context=False)
        )
    if isinstance(exc, FileNotFoundError):
        return "The input file does not exist."
    return "Unable to process the request or local configuration."


def configure(args, machine):
    manager = ConfigManager(getattr(args, "config", None))
    action = args.action
    if action is None and sys.stdin.isatty() and not machine:
        from .tui import configuration_menu
        configuration_menu(manager)
        return 0
    if action in (None, "status"):
        show(manager.status(), machine)
    elif action == "test":
        tested = manager.test(args.service or "all")
        show(tested, machine)
        if not tested or any(row["status"] != "ok" for row in tested.values()):
            return 1
    elif action == "models":
        changes = {key: value for key, value in (
            ("GEMINI_MODEL", args.text_model), ("GEMINI_VIDEO_MODEL", args.video_model),
            ("DEEPSEEK_MODEL", args.deepseek_model),
        ) if value is not None}
        manager.update(changes)
        show(manager.status(), machine)
    elif action == "delete":
        if args.service not in KEY_NAMES:
            raise ValueError("Specify one service.")
        manager.update({KEY_NAMES[args.service]: None})
        show(manager.status(), machine)
    else:
        if machine or not sys.stdin.isatty():
            raise ValueError("An interactive terminal is needed for hidden key input.")
        providers = list(KEY_NAMES) if action == "all" else [args.service]
        if any(provider not in KEY_NAMES for provider in providers):
            raise ValueError("Specify one service.")
        values = {KEY_NAMES[p]: getpass.getpass(f"{p} {'service URL' if p in ('searxng', 'vane') else 'API key'} (blank keeps current): ")
                  for p in providers}
        manager.update({k: v for k, v in values.items() if v.strip()})
        show(manager.status(), machine)
    return 0


def main(argv=None):
    tokens = sys.argv[1:] if argv is None else argv
    cli = parser(machine="--json" in tokens)
    args = cli.parse_args(tokens)
    machine = getattr(args, "json", False)
    try:
        if args.command == "menu" or (args.command is None and sys.stdin.isatty() and not machine):
            from .tui import menu
            return menu(getattr(args, "config", None), getattr(args, "output_dir", None))
        if args.command == "config":
            return configure(args, machine)
        if args.command == "doctor":
            manager = ConfigManager(getattr(args, "config", None))
            data = manager.status()
            if args.test:
                data["connection_tests"] = manager.test(args.test)
            show(data, machine)
            return int(bool(args.test and (not data["connection_tests"] or any(
                row["status"] != "ok" for row in data["connection_tests"].values()))))
        if args.command is None:
            if machine:
                show({"status": "failed", "errors": [{"code": "command_required", "message": "Provide a research command."}]}, True)
            else:
                cli.print_help()
            return 1 if machine else 0

        print_progress = lambda message: print(message, file=sys.stderr, flush=True)
        options = {
            "mock": getattr(args, "mock", False), "config": getattr(args, "config", None),
            "output_dir": getattr(args, "output_dir", None), "progress": print_progress,
        }
        if args.command == "run":
            result = run_file(args.input or app_root() / "INPUT" / "request.json", **options)
        else:
            excluded = {"command", "mock", "config", "output_dir", "json"}
            values = {k: v for k, v in vars(args).items() if k not in excluded}
            if args.command == "business":
                options_agent = {k: values.pop(k) for k in ("goal", "rounds", "max_calls")}
                if options_agent["goal"] is not None:
                    values["agent"] = options_agent
            result = run_research({"task_type": args.command, **values}, **options)
        if machine:
            show(result.payload(local=True), True)
        else:
            print(f"{result.status}: {len(result.items)} records{' (mock)' if result.is_mock else ''}; job {result.job_id}")
            if result.task_type == "search":
                print(result.answer)
                for index, source in enumerate(result.sources, 1):
                    print(f"[{index}] {source.url}")
                for gap in result.gaps:
                    print(f"? {gap}")
            if result.stats.get("discovery_outcome") == "no_new_results":
                print("No new records were found in this run.")
            if result.output_dir:
                print(result.output_dir)
            for error in result.errors:
                print(f"{error.code}: {error.message}", file=sys.stderr)
        return EXIT_CODES[result.status]
    except (ValueError, OSError, EOFError, SubprocessError) as exc:
        status, code, message = "failed", "input_error", input_error(exc)
        if isinstance(exc, ValueError) and not isinstance(exc, ValidationError) and args.command in ("config", "doctor"):
            message = str(exc)
    except KeyboardInterrupt:
        status, code, message = "cancelled", "cancelled", "Operation cancelled."
    if machine:
        show({"status": status, "errors": [{"code": code, "message": message}]}, True)
    else:
        print(message, file=sys.stderr)
    return EXIT_CODES[status]


if __name__ == "__main__":
    raise SystemExit(main())
