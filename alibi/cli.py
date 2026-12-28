"""Command line: alibi investigate | watch | review | generate | evaluate | demo | ui."""

from __future__ import annotations

import os
from pathlib import Path

import typer

from alibi.agent import Options
from alibi.api import investigate as run_investigation
from alibi.config import REPO_ROOT, load_config
from alibi.gateway import HttpAdapter, SourceAdapter
from alibi.llm.provider import ProviderUnavailable, make_provider
from alibi.report.console import summary
from alibi.report.package import Package
from alibi.review import ReviewError, load_package, record, send_back, status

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
    bundle: str = typer.Argument(..., help="incident bundle directory, or the http address of a read-only evidence source"),
    out: Path = typer.Option(..., "--out", help="output directory for package.json, report.html, trace.jsonl"),
    no_llm: bool = typer.Option(False, "--no-llm", help="reduced mode without a language model"),
    no_replay: bool = typer.Option(False, "--no-replay", help="skip replay (comparison mode)"),
    config: Path | None = typer.Option(None, "--config", help="agent config file (default config/alibi.yaml)"),
) -> None:
    """Investigate one incident bundle."""
    source = _source(bundle)
    if isinstance(source, Path):
        _keep_out_of(out, source)
    pkg = run_investigation(source, out, _options(config, no_llm, no_replay))
    _show(pkg, out)


def _source(where: str) -> Path | SourceAdapter:
    if not where.startswith(("http://", "https://")):
        if not Path(where).is_dir():
            raise typer.BadParameter(f"not a directory: {where}")
        return Path(where)
    try:
        return HttpAdapter(where)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


def _keep_out_of(out: Path, bundle: Path) -> None:
    """Outputs are never written into the evidence (rule 1), by name or through a link."""
    real = Path(os.path.realpath(out))
    # samefile also sees through a different spelling on a file system that ignores case
    if any(folder.exists() and folder.samefile(bundle) for folder in (real, *real.parents)):
        raise typer.BadParameter(f"{out} is inside the evidence at {bundle}; choose an output folder outside it")


def _show(pkg: Package, out: Path) -> None:
    rc = pkg.root_cause.suspect_id if pkg.root_cause else "none"
    typer.echo(summary(load_package(out), status(out)[1]))
    typer.echo(
        f"\nverdict={pkg.verdict} root_cause={rc} confidence={pkg.confidence['level']} "
        f"recommendation={pkg.recommendation.decision} time={pkg.usage['wall_seconds']}s -> {out}/report.html"
    )
    typer.echo(f'Decide with: alibi review {out} --by "your name" --approve | --reject "why" | --ask "what to look at"')


@app.command()
def review(
    package: Path = typer.Argument(..., exists=True, file_okay=False, help="output directory of an investigation"),
    by: str = typer.Option("", "--by", help="your name"),
    approve: bool = typer.Option(False, "--approve", help="approve the recommendation (nothing is applied)"),
    note: str = typer.Option("", "--note", help="a note with an approval; needed when the risk is HIGH"),
    reject: str = typer.Option("", "--reject", help="reject it, with the reason"),
    ask: str = typer.Option("", "--ask", help="send it back with a question, and investigate again"),
    bundle: str | None = typer.Option(None, "--bundle", help="the evidence (directory or address), needed with --ask"),
    no_llm: bool = typer.Option(True, "--no-llm/--llm", help="for the new investigation after --ask"),
    config: Path | None = typer.Option(None, "--config"),
) -> None:
    """The human gate: show a package, then approve it, reject it or send it back. Never applies anything."""
    try:
        if approve + bool(reject) + bool(ask) > 1:
            raise ReviewError("choose one of --approve, --reject and --ask")
        if ask:
            example = REPO_ROOT / "examples" / "bundles" / str(load_package(package)["incident"]["bundle"])
            source = _source(bundle) if bundle else example
            if not source.is_dir():
                raise ReviewError("give the evidence folder with --bundle, so that it can be investigated again")
            if isinstance(source, Path):
                _keep_out_of(package, source)
            pkg, new_dir = send_back(package, source, _options(config, no_llm, False), by, ask)
            _show(pkg, new_dir)
            return
        if approve or reject:
            record(package, "approve" if approve else "reject", by, note if approve else reject)
        pkg_data = load_package(package)
        gate = status(package)[1]
        typer.echo(gate if approve or reject else summary(pkg_data, gate))
        if approve and pkg_data["recommendation"]["actions"]:
            typer.echo("\nFor the person who makes the change:")
            for i, step in enumerate((x for a in pkg_data["recommendation"]["actions"] for x in a["steps"]), 1):
                typer.echo(f"  {i}. {step}")
    except ReviewError as exc:
        typer.secho(f"Not recorded: {exc}", fg="red", err=True)
        raise typer.Exit(2) from exc


@app.command()
def generate(
    out: Path = typer.Option(REPO_ROOT / "evaluation" / "data", "--out", help="where to write the sets"),
    which: str = typer.Option(
        "all", "--set", help="dev | heldout | heldout_v2 | heldout_v3 | heldout_v4 | heldout_v5 | examples | all"
    ),
) -> None:
    """Generate simulated incident bundles (and ground truth kept outside the bundles)."""
    from simulator.sets import write_sets

    for name, n in write_sets(out, which).items():
        typer.echo(f"{name}: {n} incidents")


@app.command()
def evaluate(
    data: Path = typer.Option(REPO_ROOT / "evaluation" / "data", "--data"),
    which: str = typer.Option("heldout", "--set", help="dev | heldout | heldout_v2 | heldout_v3 | heldout_v4 | heldout_v5"),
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
    _keep_out_of(out, bundle)
    pkg = run_investigation(bundle, out, _options(None, no_llm, False))
    _show(pkg, out)


@app.command()
def watch(
    source: str = typer.Option(..., "--source", help="address of the read-only evidence, for example http://host:port/evidence"),
    out: Path = typer.Option(REPO_ROOT / "out" / "watch", "--out", help="where each run's outputs are written"),
    port: int = typer.Option(8765, "--port", help="send alerts to http://127.0.0.1:PORT/alert"),
    llm: bool = typer.Option(False, "--llm", help="use the configured language model (default: reduced mode)"),
    config: Path | None = typer.Option(None, "--config"),
    open_browser: bool = typer.Option(True, "--browser/--no-browser", help="show the investigations in a browser too"),
) -> None:
    """Wait for alerts. Each one starts an investigation of what the source shows, and ends at the human gate."""
    import webbrowser

    from alibi.ui.server import Dashboard
    from alibi.ui.session import Session

    def tell(what: str, about: Session | str) -> None:
        if isinstance(about, str):
            typer.echo(f"\nAlert received, investigating {about}" if what == "alert" else f"\nCould not investigate: {about}")
        elif about.state == "done":
            _show(Package.model_validate(about.package), about.out_dir)
        else:
            typer.echo(f"The investigation did not finish: {about.error}")

    dash = Dashboard([], out, _options(config, not llm, False), port=port, source=source, on_event=tell)
    typer.echo(f"Watching {source}, read-only. Alerts go to {dash.url}alert  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(dash.url)
    try:
        dash.serve_forever()
    except KeyboardInterrupt:
        typer.echo("stopped")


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

    from alibi.ui.server import Dashboard, find_bundles

    simulated = REPO_ROOT / "examples" / "bundles"
    for folder in find_bundles(bundles or [simulated]).values():
        _keep_out_of(out, folder)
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
