# Readmission statistics across three hospitals, with Encompute

**Synthetic data only.** Every record is generated locally from a fixed seed. No real
patient, hospital or dataset is involved. Nothing this demo prints is a clinical finding.

## What it shows

Three simulated hospitals want the 30-day readmission rate and mean length of stay per
diagnosis across all three. No hospital may see another's records. The demo uses only the
released Encompute 0.3.8 artifacts: the Python wheel and the `encompute` command-line tool,
each checked against the release's `SHA256SUMS`.

**Part 1, with the wheel (steps 1 to 8).**

1. Generate three admissions tables (age band, ICD-10 diagnosis code, length of stay,
   readmission flag) and write them to `out/` for inspection.
2. Have each hospital compute its 15 per-diagnosis totals locally.
3. Declare the policy (parties, assets, purpose, a patient-level privacy budget per hospital)
   and let Encompute's compiler check it: secure aggregation of all three, with
   differential-privacy noise.
4. Show the compiler refusing programs that would release one hospital's totals, an
   un-noised sum, or the data for another purpose.
5. Let Encompute's planner choose the mechanisms.
6. Check the program against the exact answer on the pooled synthetic data.
7. and 8. Print the exact answer, the noise each named privacy level implies, and each
   hospital's budget.

**Part 2, with the command-line tool (steps 9 to 11).**

9. **A real secure-aggregation round.** Under a second agreement, in which the hospitals
   accept that the pooled totals are released exactly, a coordinator process
   (`encompute aggregate serve`) and one process per hospital (`encompute aggregate join`)
   run one round on 127.0.0.1. A small local relay records every request a hospital sends.
   The demo shows Hospital A's totals next to the masked values it actually sent, checks
   that no hospital's totals appear in anything it sent or in the coordinator's aggregate,
   receipt or log, and shows that the released pooled totals equal the exact pooled answer
   (difference 4.5e-13, from floating-point division). `encompute aggregate verify` accepts
   the signed receipt.
10. **One differentially private release with its ledger.** Step 3's program, run with
    `--ledger`: the noised totals next to the exact ones, Hospital A's signed privacy
    receipt (epsilon 0.741 of 3), and its ledger (`encompute privacy budget`).
11. **The refusals.** Releases 2 to 13 spend the rest of the budget. Release 14 is refused
    (`ENC2201 RELEASE DENIED`). A follow-up with much less noise is refused too, and a
    coordinator restarted with an empty ledger is refused by every hospital (`ENC2202`).

## What secure aggregation does and does not hide

It hides each hospital's own totals from the coordinator and from the other hospitals,
as long as the coordinator colludes with at most one hospital. It does **not** hide the
pooled totals: they are released exactly, and the coordinator sees them. With three hospitals, anyone who knows two
hospitals' totals can subtract them to get the third. Use it where releasing the pooled
totals is acceptable. It does not prove the sum is correct (a malicious coordinator can
abort a round or report a wrong sum; the receipt is a signed claim), and it does not check
what a hospital contributes.

## The honest limit of differential privacy here

The noise on each released total has standard deviation 120,000 at the "strong" level. The
largest exact total is 4,689. One release in the captured run gave 105,062 heart-failure admissions (exact: 862). Even
the average of all 13 releases the budget allows has a noise standard deviation of 33,282
(largest error 60,757 in the captured run).
The reason: in 0.3.x the noise hides a whole hospital's contribution, so with three
hospitals it swamps the answer. It becomes useful only with many sites, and per-patient
bounds for statistics are not in the release (per-patient clipping exists only for DP-SGD
fine-tuning). The demo uses the level declared in part 1 and does not tune anything to make
the result look better.

## What it does not show

- **Useful private accuracy**, for the reason above.
- **Attestation.** No TEE is used. The coordinator is not attested, so it is trusted to add
  the noise (central DP: it sees the exact sum before noise).
- **Separate machines.** Every process runs on this machine and talks on 127.0.0.1. In a
  deployment each hospital's process runs on its own machine with its own key.

Limits from the release's KNOWN_LIMITATIONS that apply: secure aggregation does not
guarantee a correct aggregate; budgets cover releases through Encompute only; a patient
held by several hospitals is protected only at group level; the privacy unit is what each
hospital declares.

## Run it

```sh
./run.sh
```

Requirements: macOS on Apple Silicon or Linux x86_64, Python 3.11 or later, `curl`, `tar`,
and access to github.com. On a Mac, both files need `brew install libomp`. On Linux the command-line tool needs glibc 2.39 or later (Ubuntu
24.04, Debian 13) and `libgomp` (`apt install libgomp1`). `run.sh` downloads the release's `SHA256SUMS`, the wheel and the
CLI archive for your platform (names taken from `SHA256SUMS`), refuses either file if its
SHA-256 does not match, unpacks the CLI archive inside the project
(`.cache/<version>/cli/`), creates a fresh `.venv`, installs the wheel with
`pip --no-index` (PyPI is never contacted) and runs the demo. Network use: those three
release files from GitHub, nothing else; the demo's processes talk on 127.0.0.1 only, with
proxy settings removed. Options: `ENCOMPUTE_VERSION=<version> ./run.sh` for a later 0.3.x release with
the same Python API and CLI (releases before 0.3.5 are affected by advisory
[GHSA-j974-rrjp-mqwq](https://github.com/BAder82t/Encompute/security/advisories/GHSA-j974-rrjp-mqwq));
`PYTHON=/path/to/python3.12 ./run.sh` to choose the interpreter.

Everything the round leaves behind is in `out/consortium/`: keys, `parties.json`, the
compiled programs, the relay's record of each request (`wire.jsonl`), aggregates, signed
receipts, coordinator and hospital logs, and the privacy ledgers. It is recreated on
every run.

## Expected output

The full run is in [`expected-output.txt`](expected-output.txt). Part 1 is deterministic.
In part 2 the keys, masks, noise and round IDs change on every run; the pooled totals,
the epsilon spent per release and the refusals do not. Abridged:

```text
== 9. A secure-aggregation round across the three hospitals ==
     totals           301           89         1582          228           55
     sent      2269865200   3414164184   3093021957   2171436397   2920292767
   Hospital A's 15 totals found anywhere in what it sent: 0
   I50 Heart failure                   862         250     4,689   29.0%          same
   Largest difference over the 15 totals: 4.5e-13  EXACT
   | AGGREGATION RECEIPT VERIFIED

== 10. One differentially private release, with the privacy ledger ==
   I50 Heart failure                 862    105,062      250    -99,479    4,689    -29,591
   Noise standard deviation on each released total: 120,000 (from the privacy receipt).

== 11. Spending the rest of the budget, and the refusals ==
   Release 13  PERMITTED  epsilon this release 0.127, spent 2.959 of 3.0
   Release 14  DENIED     error[ENC2201]: RELEASE DENIED: asset totals-a has spent epsilon 2.9595 of 3; ...
     REFUSED error[ENC2202]: asset totals-a's ledger: the ledger has 0 entries but 26 were already seen: ...
```

## Time

Measured on an Apple M3 Max (macOS 26.7.3): the captured 0.3.8 run took **65 s** from the
start of `run.sh` (downloads, checksums, unpacking, venv, install, demo) to the summary.
Two runs with an earlier 0.3 release, clone included, took **108 s** and **54 s**. The
14 secure-aggregation rounds take most of the time. The ten-minute limit is met.

## Files

- `run.sh`: setup and run, as above.
- `demo/synth.py`: the synthetic-data generator (seed 20261211; invented rates).
- `demo/demo.py`: the demo; the wheel's public Python API and the CLI's documented commands.
- `demo/rounds.py`: starts the coordinator and hospital processes for one round.
- `demo/wire.py`: the local relay that records what each hospital sends (127.0.0.1 only).
- `expected-output.txt`: a captured run (Encompute 0.3.8, macOS arm64).

## Licence

This demo is licensed under the Apache License 2.0 (`LICENSE`). It downloads and runs
[Encompute](https://github.com/BAder82t/Encompute), which is licensed separately (AGPL-3.0-only, or a
commercial licence from the copyright holder).
