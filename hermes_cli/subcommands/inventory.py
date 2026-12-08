"""``hermes inventory`` subcommand parser."""

from __future__ import annotations


def build_inventory_parser(subparsers) -> None:
    """Attach the ``inventory`` subcommand to ``subparsers``."""
    from hermes_cli.installation_inventory import cmd_inventory

    parser = subparsers.add_parser(
        "inventory", help="What is installed and configured here: model, platforms, MCP servers, plugins, skills, jobs",
        description="One document describing this Hermes home, for a client that mirrors it or compares it "
                    "with another machine. Secrets are never included: .env appears as key names only, and a "
                    "messaging bot token as a fingerprint (to tell whether two machines hold the same one).")
    parser.add_argument("--json", action="store_true", help="The full document as JSON (default: a short summary)")
    parser.add_argument("--section", action="append", default=[], metavar="NAME",
                        help="Only this section (repeatable), e.g. platforms, mcp_servers, plugins, skills")
    parser.set_defaults(func=cmd_inventory)
