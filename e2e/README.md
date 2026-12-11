# End-to-end test of the suite

A synthetic collection goes through every stage to a paper figure, and the result is held to the truth the
collection was built with.

```bash
python e2e/pipeline.py /tmp/e2e            # every stage as a CLI command; writes /tmp/e2e/e2e.json
pytest e2e                                 # two runs: same hashes, and the checks below
E2E_STRICT=1 pytest e2e                    # also compare with e2e/expected.json (same platform and versions)
jupyter lab e2e/pipeline.ipynb             # the same stages as Python calls, one section each
```

## What it checks

| Check | Rule |
|---|---|
| Deterministic | Two runs give the same hash for the raw session files, the dataset content, the analysis tables and the figure files (SOURCE_DATE_EPOCH is set). |
| NPZ = NWB | The dataset read from `dataset.npz` and the same rows read from the NWB files hash the same. |
| Truth lag | The lag of L_MOp ΔF/F behind running speed, measured on the NWB clock, is within 10 ms of 0.25 s. |
| Receipt clock | The same lag measured on the frame receipt clock is late by the median receipt latency (within 5 ms). |
| Describe | `mesokit describe` of the dataset fits in 40 lines and ends with the next command. |

Dataset content is hashed with `mesokit_schema.frame_hash(frame, exclude_sources=("nwb",))`: the `nwb`
source holds package versions and file names, which change between environments without changing data.
NWB files themselves are not byte-stable (object ids, creation dates), so their content is hashed instead.

## Install the suite

All six repositories in one environment (mesomap and paperkit are private: pip needs GitHub access):

```bash
pip install -e ./mesokit-schema -e "./mesofield[test]" -e ./mesomap -e ./datakit -e ./databench -e ./paperkit
```

Reference numbers from one run (Linux, Python 3.12): lag 246.9 and 245.4 ms (truth 250 ms); on the receipt
clock 270.6 and 269.7 ms; median receipt latency 24.2 and 24.6 ms; about 18 s for two 60 s sessions.
