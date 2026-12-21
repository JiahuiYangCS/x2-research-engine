import getpass
import json
import os
import subprocess
import sys

from pydantic import ValidationError

from .cli import input_error
from .config import KEY_NAMES, app_root
from .config_manager import ConfigManager
from .countries import MARKETS, market_label
from .engine import run_research
from .results import manifests
from .schemas import BusinessRequest, ContentRequest


def ask(label, default):
    value = input(f"{label} [{default}]: ").strip()
    if value == ":back":
        raise InterruptedError
    return value or str(default)


def toggle(label, default=True):
    value = ask(label + " (y/n)", "y" if default else "n").casefold()
    if value not in ("y", "n"):
        raise ValueError("Enter y or n.")
    return value == "y"


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def configuration_menu(manager):
    while True:
        print(f"\nShared API key file: {manager.path}")
        print("The .env.example file is a template. Input is hidden when entering keys.")
        print("\nAPI Key Configuration\n1. Status\n2. Add or replace key\n3. Delete key"
              "\n4. Configure all keys\n5. Test one or all configured APIs\n6. Model configuration\n0. Back")
        try:
            action = input("Select an option: ").strip()
            if action == "0":
                return
            if action == "1":
                show(manager.status())
            elif action in ("2", "3"):
                provider = ask(f"Service ({'/'.join(KEY_NAMES)})", "gemini").lower()
                if provider not in KEY_NAMES:
                    raise ValueError("Unknown service.")
                label = "Service URL" if provider in ("searxng", "vane") else "API key"
                value = getpass.getpass(f"{label} (blank keeps current): ") if action == "2" else None
                if action == "3" or value.strip():
                    manager.update({KEY_NAMES[provider]: value})
                show(manager.status())
            elif action == "4":
                values = {key: getpass.getpass(f"{name} {'service URL' if name in ('searxng', 'vane') else 'API key'} (blank keeps current): ")
                          for name, key in KEY_NAMES.items()}
                manager.update({k: v for k, v in values.items() if v.strip()})
                show(manager.status())
            elif action == "5":
                provider = ask(f"Service (all/{'/'.join(KEY_NAMES)})", "all").lower()
                if provider not in ("all", *KEY_NAMES):
                    raise ValueError("Unknown service.")
                if toggle("Run live connection test now? API quota may be used", False):
                    show(manager.test(provider))
            elif action == "6":
                settings = manager.settings()
                text = ask("Gemini text model", settings.model)
                video = ask("Gemini video model", settings.video_model)
                deepseek = ask("DeepSeek text model", settings.deepseek_model)
                manager.update({"GEMINI_MODEL": text, "GEMINI_VIDEO_MODEL": video, "DEEPSEEK_MODEL": deepseek})
            else:
                print("Choose a listed option.")
        except (ValueError, OSError, subprocess.SubprocessError):
            print("Invalid selection or configuration could not be saved.")
        except (InterruptedError, KeyboardInterrupt):
            print("\nReturning to previous menu.")
            return


def open_directory(path):
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def run_interactive(option, manager, output_dir):
    print("Enter :back at a prompt to return to the menu.")
    mock = toggle("Mock Mode")
    only_new = toggle("Only return new discoveries from this collection")
    print("The result limit applies to this run.")
    if option == "1":
        print("Markets: " + ", ".join(market_label(code) for code in MARKETS))
        print("Other markets can use their two-letter ISO code and English search templates.")
        request = BusinessRequest(
            country=ask("Country code", "JP"), industry=ask("Industry", "FPV drone"),
            business_type=ask("Business type", "all"), limit=ask("Limit", 10),
            find_email=toggle("Find business email"), verify_email=toggle("Verify business email"),
            notes=ask("Notes (optional)", ""), only_new=only_new,
        )
    else:
        request = ContentRequest(
            topic=ask("Topic", "FPV drone"), platform=ask("Platform", "youtube"), days=int(ask("Days", 30)),
            content_type=ask("Content type", "all"), limit=ask("Limit", 10),
            analyze_top=ask("Videos to analyze", 3), notes=ask("Notes (optional)", ""), only_new=only_new,
        )
    show(request.model_dump())
    if not toggle(f"Run in {'Mock' if mock else 'Live'} Mode?", False):
        return
    result = run_research(request, mock=mock, config=manager.path, output_dir=output_dir, progress=print)
    print(f"Status: {result.status}; {len(result.items)} records; job {result.job_id}")
    if result.stats.get("discovery_outcome") == "no_new_results":
        print("Search completed. This batch had no new matches.")
    if "history_runs" in result.stats:
        print(f"Related history: {result.stats['history_runs']} runs; "
              f"skipped {result.stats['skipped_seen']} previously seen candidates.")
    for error in result.errors:
        print(f"{error.code}: {error.message}")
    if result.output_dir:
        print(result.output_dir)
        if toggle("Open output directory?", False):
            open_directory(result.output_dir)


def menu(config=None, output_dir=None):
    manager = ConfigManager(config)
    while True:
        print("\nX2 Research Engine\n======================================"
              "\n1. Business Research\n2. Content Research\n3. API Key Configuration"
              "\n4. Results and Exports\n5. System Check\n6. Upstream / Downstream Integrations"
              "\n7. User Guide\n0. Exit")
        try:
            option = input("\nSelect an option: ").strip()
            if option == "0":
                return 0
            if option in ("1", "2"):
                run_interactive(option, manager, output_dir)
            elif option == "3":
                configuration_menu(manager)
            elif option == "4":
                jobs = manifests(output_dir or manager.settings().output_dir)[:20]
                for idx, (directory, manifest) in enumerate(jobs, 1):
                    print(f"{idx}. {manifest.task_type} {manifest.status} "
                          f"({manifest.result_count}{', mock' if manifest.is_mock else ''}) {directory}")
                if jobs and (idx := int(ask("Open output number (0 goes back)", 0))) in range(1, len(jobs) + 1):
                    open_directory(jobs[idx - 1][0])
                elif not jobs:
                    print("No completed output bundles.")
            elif option == "5":
                show(manager.status())
            elif option == "6":
                print("\nUpstream: INPUT/request.json or Python/MCP run_research.")
                print("CLI: x2-research run INPUT/request.json --mock --json")
                print("Downstream: email uses dealers.json; video uses content.json and briefs.json.")
                print("Option 4 opens exported job folders. Each job has a manifest.json index.")
                print(f"Output: {output_dir or manager.settings().output_dir}")
                print(f"Interface guide in the distribution: {app_root() / 'INTERFACE.md'}")
            elif option == "7":
                print(f"Step-by-step guide in the distribution: {app_root() / 'TUI_GUIDE.md'}")
                print("Choose 1 or 2, use Enter for defaults, and confirm with y. Type :back in a prompt to return.")
                print("Option 3 manages API keys; option 5 shows the effective settings and timeout.")
            else:
                print("Choose a listed option.")
        except (KeyboardInterrupt, InterruptedError):
            print("\nReturning to the menu.")
        except (ValidationError, ValueError, OSError) as exc:
            print(input_error(exc))
        except EOFError:
            return 0
