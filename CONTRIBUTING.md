# Contributing

1. Fork and branch from `main`.
2. Run the checks before you open a pull request:

   ```bash
   pip install -r requirements-dev.txt
   ruff check . && ruff format --check .
   python -m pytest -q
   ```

3. A new solver must return trips that pass `routeopt.evaluate.check`. Add a
   test that runs it on asymmetric and symmetric instances.
4. If you change a solver, rerun the benchmark and commit the new
   `docs/results.md` in the same pull request:

   ```bash
   python -m routeopt benchmark --out docs/results.md --plots docs/img
   ```

5. Synthetic data only. Do not commit real store locations or any maps API keys.
