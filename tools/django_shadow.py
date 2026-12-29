"""Retain the original Django benchmark command."""
from application_shadow import run

if __name__ == "__main__":
    run("django")
