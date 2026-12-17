"""Hypothesis profiles (WP-03): `dev` is the fast default for local runs and pre-push; CI sets
HYPOTHESIS_PROFILE=ci for the heavier, reproducible run (derandomized; a failure prints the
reproduction blob)."""

import os

from hypothesis import settings

settings.register_profile("dev", max_examples=25, deadline=None)
settings.register_profile("ci", max_examples=300, deadline=None, derandomize=True, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))
