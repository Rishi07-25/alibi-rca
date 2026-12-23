"""Command line: alibi investigate | generate | evaluate | demo | ui."""

from __future__ import annotations

from pathlib import Path

import typer

from alibi.agent import Options
from alibi.api import investigate as run_investigation
from alibi.config import REPO_ROOT, load_config
from alibi.llm.provider import ProviderUnavailable, make_provider

app = typer.Typer(add_completion=False, help="Alibi: incident root cause agent that tests its suspects.")


def _options(config: Path | None, no_llm: bool, no_replay: bool) -> Options:
    cfg = load_config(config)
    provider = None
    if not no_llm:
        try:
            provider = make_provider(cfg.llm)
        except ProviderUnavailable as exc:
            typer.secho(f"LLM unavailable ({exc}); running in reduced --no-llm mode", fg="yellow", err=True)
    if provider is None:
        typer.secho(
            "REDUCED MODE: no language model. Detection, checks, replay and confidence rules are unchanged; "
            "hypotheses and prose are templated by code.",
            fg="yellow",
            err=True,
        )
    return Options(config=cfg, provider=provider, use_replay=not no_replay)


@app.command()
def investigate(
    bundle: Path = typer.Argument(..., exists=True, file_okay=False, help="incident bundle directory"),
    out: Path = typer.Option(..., "--out", help="output directory for package.json, report.html, trace.jsonl"),
    no_llm: bool = typer.Option(False, "--no-llm", help="reduced mode without a language model"),
    no_replay: bool = typer.Option(False, "--no-replay", help="skip replay (comparison mode)"),
    config: Path | None = typer.Option(None, "--config", help="agent config file (default config/alibi.yaml)"),
) -> None:
    """Investigate one incident bundle."""
    pkg = run_investigation(bundle, out, _options(config, no_llm, no_replay))
    rc = pkg.root_cause.suspect_id if pkg.root_cause else "none"
    typer.echo(
        f"verdict={pkg.verdict} root_cause={rc} confidence={pkg.confidence['level']} "
        f"time={pkg.usage['wall_seconds']}s -> {out}/report.html"
    )


@app.command()
def generate(
    out: Path = typer.Option(REPO_ROOT / "evaluation" / "data", "--out", help="where to write the sets"),
    which: str = typer.Option("all", "--set", help="dev | heldout | heldout_v2 | examples | all"),
) -> None:
    """Generate simulated incident bundles (and ground truth kept outside the bundles)."""
    from simulator.sets import write_sets

    for name, n in write_sets(out, which).items():
        typer.echo(f"{name}: {n} incidents")


@app.command()
def evaluate(
    data: Path = typer.Option(REPO_ROOT / "evaluation" / "data", "--data"),
    which: str = typer.Option("heldout", "--set", help="dev | heldout | heldout_v2"),
    out: Path = typer.Option(REPO_ROOT / "evaluation" / "results", "--out"),
    repeats: int = typer.Option(5, "--repeats"),
    no_llm: bool = typer.Option(False, "--no-llm"),
    config: Path | None = typer.Option(None, "--config"),
    llm_repeats: int = typer.Option(1, "--llm-repeats", help="repeats of the model version (stability)"),
    resume: bool = typer.Option(False, "--resume", help="reuse cached model runs after a quota stop"),
) -> None:
    """Run the comparison versions on a set and score them against ground truth."""
    from evaluation.run import evaluate_set

    opts = _options(config, no_llm, False)
    report = evaluate_set(
        data / which,
        out / which,
        opts.config,
        repeats=repeats,
        no_llm=no_llm,
        provider=opts.provider,
        llm_repeats=llm_repeats,
        resume=resume,
    )
    typer.echo(report)


@app.command()
def demo(
    out: Path = typer.Option(REPO_ROOT / "out" / "demo", "--out"), no_llm: bool = typer.Option(True, "--no-llm/--llm")
) -> None:
    """Run the running example end to end."""
    bundle = REPO_ROOT / "examples" / "bundles" / "running_example"
    if not bundle.is_dir():
        from simulator.sets import write_sets

        write_sets(REPO_ROOT / "examples", "examples")
    pkg = run_investigation(bundle, out, _options(None, no_llm, False))
    rc = pkg.root_cause
    typer.echo(f"verdict: {pkg.verdict}")
    typer.echo(f"root cause: {rc.suspect_id + ' - ' + rc.summary if rc else 'none'}")
    typer.echo(f"confidence: {pkg.confidence['level']} ({pkg.confidence['rule']})")
    for c in pkg.contributors:
        typer.echo(f"contributor: {c['suspect_id']} - {c['reason']}")
    for r in pkg.rejected_suspects:
        typer.echo(f"rejected: {r['suspect_id']} - {r['reason']}")
    typer.echo(f"report: {out / 'report.html'}")


@app.command()
def ui(
    bundles: list[Path] = typer.Option(
        [], "--bundles", exists=True, file_okay=False, help="a bundle, or a folder of bundles (default: the examples)"
    ),
    out: Path = typer.Option(REPO_ROOT / "out" / "ui", "--out", help="where each run's three outputs are written"),
    port: int = typer.Option(8765, "--port"),
    llm: bool = typer.Option(False, "--llm", help="use the configured language model (default: reduced mode)"),
    config: Path | None = typer.Option(None, "--config"),
    open_browser: bool = typer.Option(True, "--browser/--no-browser", help="open the dashboard in a browser"),
) -> None:
    """Local dashboard: pick an incident, watch the investigation, inspect the evidence. Only reachable from this computer."""
    import webbrowser

    from alibi.ui.server import Dashboard

    simulated = REPO_ROOT / "examples" / "bundles"
    dash = Dashboard(bundles or [simulated], out, _options(config, not llm, False), port=port, simulated_root=REPO_ROOT)
    typer.echo(f"Dashboard: {dash.url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(dash.url)
    try:
        dash.serve_forever()
    except KeyboardInterrupt:
        typer.echo("stopped")


if __name__ == "__main__":
    app()
