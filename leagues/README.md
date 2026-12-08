# Licensed historical results

Place only historical results files that Sports Machine is explicitly licensed to
store and use for the intended scoring/backtesting purpose in this directory.

Expected layout:

```text
leagues/
  <league-name>/
    data/
      results.csv
```

The scoring workflow reads `leagues/*/data/*.csv`. A CSV placed directly in
`leagues/` or in a different folder will not be loaded.

Do not add private-use datasets or assume that publicly downloadable data grants
commercial, automated-processing, or model-training rights. Record the provider,
licence, permitted uses, coverage, and retrieval date before adding a dataset.

No sample, synthetic, or placeholder results are included. Until a properly
licensed dataset is supplied, the scoring workflow must stop rather than report
unverified performance.
