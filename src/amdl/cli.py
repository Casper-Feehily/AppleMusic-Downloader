"""AMDL command-line interface."""

from __future__ import annotations

import sys
from typing import get_args

import click

from amdl import __version__
from amdl.output_layout import LayoutDownloader, OutputLayout, OutputNames, OutputPathFormatter


@click.group(invoke_without_command=True)
@click.version_option(__version__, prog_name="amdl")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """AppleMusic Downloader (amdl) — download songs, MVs, lyrics and more."""
    if ctx.invoked_subcommand is None and not ctx.args:
        click.echo(ctx.get_help())


@cli.command("server")
@click.option("--host", default="127.0.0.1", show_default=True, help="Listen address.")
@click.option("--port", default=8000, show_default=True, type=int, help="Listen port.")
@click.option(
    "--log-level",
    default="info",
    show_default=True,
    type=click.Choice(["debug", "info", "warning", "error"], case_sensitive=False),
    help="Log level.",
)
def server_cmd(host: str, port: int, log_level: str) -> None:
    """Start the API server."""
    from amdl.server import run_server
    run_server(host=host, port=port, log_level=log_level)


@cli.command("desktop")
def desktop_cmd() -> None:
    """Launch the desktop app."""
    from amdl.server import run_desktop
    run_desktop()


def main() -> None:
    """AMDL entry point.

    Routes to:
      - ``amdl server`` / ``amdl --server`` → API server
      - ``amdl desktop`` / ``amdl --desktop`` → desktop GUI
      - ``amdl --gamdl-help`` → gamdl CLI full help
      - anything else → passthrough to gamdl CLI
    """
    args = sys.argv[1:]

    # ── backward-compat: --server / --desktop flags ──────────
    if args and args[0] == "--server":
        from amdl.server import run_server
        host, port, log_level = "127.0.0.1", 8000, "info"
        i = 1
        while i < len(args):
            if args[i] == "--host" and i + 1 < len(args):
                host = args[i + 1]; i += 2
            elif args[i] == "--port" and i + 1 < len(args):
                port = int(args[i + 1]); i += 2
            elif args[i] == "--log-level" and i + 1 < len(args):
                log_level = args[i + 1]; i += 2
            else:
                i += 1
        run_server(host=host, port=port, log_level=log_level)
        return

    if args and args[0] == "--desktop":
        from amdl.server import run_desktop
        run_desktop()
        return

    if args and args[0] in ("server", "desktop", "--version"):
        cli(args=args, standalone_mode=False)
        return

    if not args or args[0] in ("--help", "-h"):
        click.echo(_HELP)
        return

    if args[0] == "-V":
        click.echo(f"amdl {__version__}")
        return

    if args[0] == "--gamdl-help":
        _passthrough_to_gamdl(["--help"])
        return

    _passthrough_to_gamdl(args)


def _download_arguments(args: list[str], commands: set[str]) -> list[str]:
    """Accept Gamdl subcommands as well as AMDL's existing URL syntax."""
    root_options = []
    aliases = {
        "-o": "--output-dir",
        "--output-path": "--output-dir",
        "--wvd-path": "--device-path",
        "--no-synced-lyrics": "--no-lyrics-file",
        "--synced-lyrics-format": "--lyrics-file-format",
        "--use-wrapper": "--auth-mode=wrapper",
    }
    translated = []
    index = 0
    while index < len(args):
        arg = args[index]
        name, sep, value = arg.partition("=")
        if name in {"--config", "--config-path", "--no-config", "--no-config-file"}:
            root_name = {"--config-path": "--config", "--no-config-file": "--no-config"}.get(name, name)
            root_options.append(root_name + sep + value)
            if root_name == "--config" and not sep and index + 1 < len(args):
                index += 1
                root_options.append(args[index])
        elif name in {"--wrapper-decrypt-host", "--wrapper-decrypt-port"}:
            if not sep and index + 1 < len(args):
                index += 1
        elif arg == "-c":
            translated.extend(["--auth-mode=cookies", "--cookies-path"])
        elif name == "--wrapper-url" and (sep or index + 1 < len(args)):
            if not sep:
                index += 1
                value = args[index]
            if value.rstrip("/") == "http://127.0.0.1":
                value = "http://127.0.0.1:8080"
            translated.extend([name, value])
        elif arg == "--read-urls-as-txt":
            pass  # Gamdl 4 expands URL lists automatically.
        elif arg == "--":
            translated.extend(args[index:])
            break
        else:
            translated.append(aliases.get(name, name) + sep + value)
        index += 1

    if translated and translated[0] not in commands | {"--help", "--version", "-v"}:
        translated.insert(0, "rip")
    return [*root_options, *translated]


def _passthrough_to_gamdl(args: list[str]) -> None:
    from copy import copy

    from gamdl.cli.commands import runner
    from gamdl.cli.main import main as upstream

    command = copy(upstream)
    command.commands = upstream.commands.copy()
    rip = copy(upstream.commands["rip"])
    original = rip.callback

    def run_with_layout(output_layout, synced_lyrics_only, **options):
        if synced_lyrics_only:
            _download_synced_lyrics(output_layout, **options)
            return
        formatter = runner._formatter
        downloader = runner.Downloader

        def make_formatter(settings):
            upstream_paths = formatter(settings)
            options = vars(upstream_paths).copy()
            root = options.pop("output_dir")
            paths = OutputPathFormatter(root, **options)
            paths.names = OutputNames.for_layout(paths, output_layout)
            paths.per_track_covers = paths.names is not None
            return paths

        runner._formatter = make_formatter
        runner.Downloader = LayoutDownloader
        try:
            return original(**options)
        finally:
            runner._formatter = formatter
            runner.Downloader = downloader

    rip.callback = run_with_layout
    rip.params = [*rip.params, click.Option(
        ["--output-layout"],
        type=click.Choice(get_args(OutputLayout)),
        default="artist_album",
        show_default=True,
        help="Save by artist and album, by artist only, or directly in the output directory.",
    ), click.Option(
        ["--synced-lyrics-only"], is_flag=True, help="Save synchronized lyrics without downloading media.",
    )]
    command.commands["rip"] = rip
    command(args=_download_arguments(args, set(command.commands)), prog_name="amdl")



def _download_synced_lyrics(output_layout, **options) -> None:
    from pathlib import Path

    from gamdl.cli.commands.input_urls import expand_rip_inputs

    from amdl.core_downloader import download_urls

    urls = expand_rip_inputs(options["urls"])
    if not urls:
        raise click.UsageError("Provide at least one Apple Music URL or ISRC input")
    use_wrapper = options["auth_mode"] == "wrapper"
    cookies_path = options["cookies_path"]
    if not use_wrapper and (not cookies_path or options["auth_mode"] == "media-user-token"):
        raise click.UsageError("Lyrics-only downloads require Wrapper or an exported cookies file")
    if download_urls(
        urls=list(urls),
        cookies_path=Path(cookies_path) if cookies_path else None,
        use_wrapper=use_wrapper,
        wrapper_url=options["wrapper_url"],
        output_path=Path(options["output_dir"] or "./Apple Music"),
        output_layout=output_layout,
        synced_lyrics_only=True,
        synced_lyrics_format=options["lyrics_file_format"],
        overwrite=options["overwrite"],
        language=options["language"],
        template_folder_album=options["album_folder_template"],
        template_folder_compilation=options["compilation_folder_template"],
        template_folder_no_album=options["no_album_folder_template"],
        template_file_single_disc=options["single_disc_file_template"],
        template_file_multi_disc=options["multi_disc_file_template"],
        template_file_no_album=options["no_album_file_template"],
        truncate=options["truncate"],
    ):
        raise SystemExit(1)


_HELP = f"""\
AppleMusic Downloader (amdl) v{__version__}

Usage:
  amdl server [--host HOST] [--port PORT]   Start API server
  amdl desktop                            Launch desktop app
  amdl rip [OPTIONS] URL...               Download songs, albums or playlists
  amdl --gamdl-help                       Show all Gamdl commands
  amdl rip --help                         Show download options

Examples:
  amdl rip --auth-mode wrapper --song-codec alac URL
  amdl rip --auth-mode cookies --cookies-path cookies.txt --output-dir ./Music URL
  amdl -c cookies.txt -o ./Music --output-layout flat URL
"""
