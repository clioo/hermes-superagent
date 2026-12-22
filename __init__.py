"""Hermes plugin entry point. Installing it reads nothing until a person chooses a group."""


def register(ctx):
    from .superagent.cli import register as connect

    connect(ctx)
