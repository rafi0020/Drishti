"""
main.py — conversational CV agent CLI.

Run without arguments to enter an interactive session:

    python main.py

Describe a CV problem and the agents will work through it with you.
Type "help" for commands. Works like Claude Code or similar coding agents.
"""

from __future__ import annotations

import sys
import uuid
import os
import shutil
import subprocess

from langgraph.types import Command
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.table import Table
from rich.status import Status
from rich.markdown import Markdown

import config
from graph import build_graph
from state import new_state

console = Console()

PHASE_NAMES = {
    "intake": "Product Intake & PRD Alignment",
    "architecture": "CV System Architecture Design",
    "data": "Data Engineering & Pipeline Setup",
    "curation": "Dataset Curation & Annotation Planning",
    "mlops": "MLOps & CI/CD Pipeline Design",
    "codegen": "Application Code Generation",
    "optimize": "Model Export & Hardware Optimization",
    "review": "Security & Quality Code Review",
    "testing": "Test Suite & Latency Benchmarking",
    "documentation": "Production Documentation & API Guides",
    "monitor": "SRE & Monitoring Setup",
}

_last_workspace = None
_last_state = None


# ── Welcome ─────────────────────────────────────────────────────────────


def print_welcome():
    welcome = Panel(
        "[bold cyan]CV Agent Ecosystem[/bold cyan] — conversational coding agent\n\n"
        "Describe a computer-vision problem. The agent team will work through it with you.\n\n"
        "[bold]Commands:[/bold] [green]help[/green]  [green]status[/green]  [green]workspace[/green]  [green]run tests[/green]  [green]exit[/green]",
        border_style="blue",
        title="🚀 cv-agent",
    )
    console.print(welcome)


# ── Pipeline runner ─────────────────────────────────────────────────────


def run(problem: str) -> dict:
    """Headless run for tests and scripts: approves every gate, returns the final state."""
    app = build_graph()
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 100}
    result = app.invoke(new_state(problem), cfg)
    for _ in range(40):
        if not (isinstance(result, dict) and result.get("__interrupt__")):
            break
        result = app.invoke(Command(resume="approve"), cfg)
    return dict(app.get_state(cfg).values)


def run_pipeline(problem: str):
    global _last_workspace, _last_state

    app = build_graph()
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    active_state = new_state(problem)
    _last_workspace = active_state["workspace"]

    console.print(f"\n[bold cyan]→ Starting pipeline for:[/bold cyan] {problem}\n")

    while True:
        interrupted = False
        interrupt_val = None

        with Status("[bold green]Running agents...[/bold green]", spinner="dots") as status:
            for chunk in app.stream(active_state, cfg, stream_mode="updates"):
                if "__interrupt__" in chunk:
                    interrupted = True
                    interrupt_val = chunk["__interrupt__"][0].value
                    break
                for node_name, node_update in chunk.items():
                    status.stop()
                    _handle_node_update(node_name, node_update)
                    status.start()

        if not interrupted:
            final_state = app.get_state(cfg).values
            _last_state = final_state
            _print_summary(final_state)
            return final_state

        reply = _ask_inline(interrupt_val)
        active_state = Command(resume=reply)


def _handle_node_update(node_name: str, update: dict):
    if node_name == "human":
        return
    if node_name == "gate":
        for d in update.get("decisions_log", []):
            console.print(f"  [bold yellow]✓[/bold yellow] {d['decision']}")
        return

    phase = update.get("phase", node_name)
    phase_title = PHASE_NAMES.get(phase, node_name.upper())
    title = f"  {node_name.upper()}  •  {phase_title}  "

    tb = Table.grid(expand=True)
    tb.add_column(style="bold cyan", width=14)
    tb.add_column()

    for d in update.get("decisions_log", []):
        tb.add_row("→", d["decision"])

    for f in update.get("generated_files", []):
        tb.add_row("📄", f"[green]{f}[/green]")

    for e in update.get("escalations", []):
        tb.add_row("⚠", f"[yellow]{e['question'][:150]}[/yellow]")

    console.print(Panel(tb, title=title, border_style="green", padding=(0, 1)))


def _ask_inline(payload: dict) -> str:
    phase = payload.get("phase", "intake")
    questions = payload.get("questions", [])

    console.print()
    tb = Table.grid(expand=True)
    tb.add_column()
    for q in questions:
        tb.add_row(f"[cyan]? {q}[/cyan]")

    console.print(Panel(tb, title=f" PM — {phase.upper()} ", border_style="yellow"))

    if config.AUTO_APPROVE:
        console.print("[dim]  → auto-approve[/dim]")
        return "approve"

    try:
        reply = console.input("[bold green]  your reply >[/bold green] ").strip()
        return reply or "approve"
    except EOFError:
        return "approve"


def _print_summary(state: dict):
    prd = state.get("prd", {})
    metrics = prd.get("success_metrics", {})

    m_table = Table(expand=True, border_style="cyan")
    m_table.add_column("Metric", style="bold cyan")
    m_table.add_column("Value", style="white")
    for k, v in metrics.items():
        m_table.add_row(str(k), str(v))

    files = sorted(set(state.get("generated_files", [])))
    f_table = Table(expand=True, border_style="green")
    f_table.add_column("File", style="green")
    f_table.add_column("Owner", style="cyan")
    import templates
    for f in files:
        owner = templates.OWNER.get(f, "codegen")
        f_table.add_row(f, owner)

    rr = state.get("artifacts", {}).get("review_report", {})
    verdict = rr.get("verdict", "N/A")
    verdict_style = "bold green" if "pass" in str(verdict).lower() or "approve" in str(verdict).lower() else "bold yellow"

    summary = Table.grid(expand=True)
    summary.add_column(width=18)
    summary.add_column()
    summary.add_row("Workspace", f"[bold cyan]{state.get('workspace')}[/bold cyan]")
    summary.add_row("Files", str(len(files)))
    summary.add_row("Review", f"[{verdict_style}]{verdict}[/{verdict_style}]")
    summary.add_row("Decisions", f"{len(state.get('decisions_log', []))} logged")

    console.print()
    console.print(Panel(summary, title="[bold green]✔ Pipeline Complete[/bold green]", border_style="green"))
    console.print(m_table)
    if files:
        console.print(f_table)


# ── Commands ─────────────────────────────────────────────────────────────


def cmd_status():
    """Show last pipeline state."""
    global _last_state, _last_workspace
    if _last_state is None:
        console.print("[yellow]No pipeline has been run yet.[/yellow] Describe a problem to start one.")
        return
    s = _last_state
    prd = s.get("prd", {})
    console.print(f"[bold]Workspace:[/bold] [cyan]{s.get('workspace')}[/cyan]")
    console.print(f"[bold]Files:[/bold] {len(s.get('generated_files', []))}")
    console.print(f"[bold]Decisions:[/bold] {len(s.get('decisions_log', []))}")
    console.print(f"[bold]Confidence:[/bold] {prd.get('confidence', 0):.2f}")
    console.print(f"[bold]Metrics:[/bold] {prd.get('success_metrics', {})}")


def cmd_workspace():
    """List generated files."""
    global _last_workspace
    if _last_workspace is None or not os.path.isdir(_last_workspace):
        console.print("[yellow]No workspace found. Run a pipeline first.[/yellow]")
        return
    console.print(f"[bold]Workspace:[/bold] [cyan]{_last_workspace}[/cyan]")
    for root, dirs, files in os.walk(_last_workspace):
        level = root.replace(_last_workspace, "").count(os.sep)
        indent = "  " * level
        console.print(f"{indent}[bold]{os.path.basename(root)}/[/bold]")
        subindent = "  " * (level + 1)
        for f in files:
            console.print(f"{subindent}[green]{f}[/green]")


def cmd_run_tests():
    """Run pytest on the last generated project's test suite."""
    global _last_workspace
    if _last_workspace is None or not os.path.isdir(_last_workspace):
        console.print("[yellow]No workspace found. Run a pipeline first.[/yellow]")
        return
    tests_dir = os.path.join(_last_workspace, "tests")
    if not os.path.isdir(tests_dir):
        console.print(f"[yellow]No tests/ directory in {_last_workspace}[/yellow]")
        return
    console.print(f"[bold cyan]Running tests in {_last_workspace}...[/bold cyan]")
    env = os.environ.copy()
    env["PYTHONPATH"] = _last_workspace
    result = subprocess.run(
        [sys.executable, "-m", "pytest", tests_dir, "-v", "--tb=short"],
        capture_output=True, text=True, timeout=60,
        env=env,
    )
    if result.returncode == 0:
        console.print(f"[bold green]All tests passed.[/bold green]")
    else:
        console.print("[bold red]Some tests failed:[/bold red]")
    # Show last 30 lines
    combined = (result.stdout + "\n" + result.stderr).strip().splitlines()
    for line in combined[-30:]:
        console.print(f"  {line}")


def cmd_help():
    console.print(Panel(
        "[bold cyan]cv-agent CLI Commands[/bold cyan]\n\n"
        "Describe a [bold]computer-vision problem[/bold] and the agent team will work through it.\n\n"
        "  [green]<any description>[/green]    Start a new pipeline for this problem\n"
        "  [green]status[/green]               Show last pipeline state\n"
        "  [green]workspace[/green]            List generated project files\n"
        "  [green]run tests[/green]            Run pytest on the last generated project\n"
        "  [green]help[/green]                 Show this message\n"
        "  [green]exit[/green]                 Quit\n\n"
        "[dim]Set CVAE_AUTO_APPROVE=1 for non-interactive pipeline mode.[/dim]",
        border_style="blue",
        title="📖 help",
    ))


# ── Main loop ──────────────────────────────────────────────────────────


def main():
    print_welcome()

    while True:
        try:
            line = console.input("\n[bold blue]cv-agent>[/bold blue] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[yellow]Goodbye.[/yellow]")
            break

        if not line:
            continue

        if line.lower() in ("exit", "quit", "q"):
            console.print("[yellow]Goodbye.[/yellow]")
            break

        if line.lower() in ("help", "?"):
            cmd_help()
            continue

        if line.lower() == "status":
            cmd_status()
            continue

        if line.lower() == "workspace":
            cmd_workspace()
            continue

        if line.lower() in ("run tests", "test", "run test"):
            cmd_run_tests()
            continue

        if line.lower() in ("clear", "cls"):
            os.system("cls" if os.name == "nt" else "clear")
            print_welcome()
            continue

        # Anything else is treated as a problem description
        try:
            run_pipeline(line)
        except Exception as e:
            console.print(f"[bold red]Error:[/bold red] {e}")


if __name__ == "__main__":
    main()
