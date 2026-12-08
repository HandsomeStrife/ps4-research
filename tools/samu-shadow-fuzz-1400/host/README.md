# Host-side FUZ format tools

These files implement the deterministic content-only job format and the fail-closed log scorer. They are offline host code; no console sender or payload is included.

## Genuine input

Set `PS4_GENUINE_MODULE` to your own legally obtained raw genuine module image. No genuine bytes are bundled. For the research target this image must cover the documented offsets through the final segment; the validator checks each job's old byte against this input.

```bash
export PS4_GENUINE_MODULE=/path/to/private/genuine-module
python3 gen_job.py gen --seed 0x500 --region mixed --out /tmp/example-job.bin
python3 gen_job.py validate /tmp/example-job.bin
python3 gen_job.py dump /tmp/example-job.bin
```

`gen_job.py batch` generates a deterministic seed range. `fuzz_score.py LOG [--json]` parses a sanitised log and returns nonzero on any anomaly or acceptance; it never treats a stop as a fitness score.

The original research used an embedded proprietary genuine image. The public copy instead accepts user-supplied bytes and otherwise retains the deterministic generator/validator/scorer logic.
