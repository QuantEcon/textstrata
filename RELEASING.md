# Releasing

1. On `main`, set `__version__` in `src/textstrata/__init__.py` and date that version's section in `CHANGELOG.md`. Merge with CI green.
2. Tag the merge commit and push the tag:

   ```sh
   git tag v0.1.0
   git push origin v0.1.0
   ```

3. The `Release` workflow checks that the tag matches the version, runs lint and tests, builds the package, publishes it to PyPI and creates the GitHub release from the changelog section.

PyPI publishing uses trusted publishing, so no token is stored. Once, before the first release, add a publisher to the `textstrata` project on PyPI (a pending publisher if the project does not exist yet): owner `QuantEcon`, repository `textstrata`, workflow `release.yml`, environment `pypi`. Without it the `pypi` job fails and the GitHub release is still created.

A published version cannot be replaced. If a release is wrong, fix it and release the next version.
