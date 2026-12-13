"""Readmission statistics across three simulated hospitals, with Encompute.

Run through ../run.sh, which installs the released wheel in a fresh virtual
environment. SYNTHETIC DATA ONLY: nothing printed here is a clinical finding.

Part 1, with the released wheel (the Python SDK): declare the parties,
assets and privacy budgets; compile the program and check its policy;
refuse programs that would release a hospital's own totals; plan the
mechanisms; account for the privacy budget.

Part 2, with the release's command-line tool (run.sh unpacks it from the
release's CLI archive): a real secure-aggregation round across the three
hospitals' own processes, one differentially private release with its
privacy ledger, and the refusals the ledger enforces. The coordinator and
hospital processes run on this machine and talk on 127.0.0.1 only.
"""


import argparse
import json
import math
import shutil
import statistics
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # run with python -I: add only this directory

import encompute as e  # noqa: E402
from encompute import Tensor, secret  # noqa: E402

import rounds  # noqa: E402
import synth  # noqa: E402

PURPOSE = "readmission-study"
BOUND = 10_000.0  # public: agreed in advance; every hospital's totals have L2 norm below it
SCALE = 1 << 20  # fixed-point scale of the secure-aggregation encoding
N = 3 * len(synth.DIAGNOSES)  # 15 totals per hospital
SITES = "abc"


def step(n: object, title: str, *plain: str) -> None:
    print(f"\n== {n}. {title} ==")
    for line in plain:
        print(line)


def section(text: str, title: str) -> list:
    """One section of an Encompute report: its heading line to the next blank line."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(title))
    end = start + 1
    while end < len(lines) and lines[end].strip():
        end += 1
    return lines[start:end]


def indent(lines: list) -> None:
    for l in lines:
        print("   | " + l)


# -- The collaboration, in Encompute's terms ----------------------------------

research = e.Party("research", "Research team")
hospital = {x: e.Party(f"hospital-{x}", synth.HOSPITALS[x]["name"]) for x in SITES}


def contributions(epsilon: float = 3.0, delta: float = 1e-6) -> dict:
    """Each hospital's 15 totals: only the research team may learn them, only
    inside an aggregate, only for the study, under a patient-level budget."""
    return {x: e.asset(f"totals-{x}", owner=hospital[x], readers=[research], purposes=[PURPOSE],
                       release="aggregate_only", kind="tensor",
                       privacy=e.DP(epsilon, delta, unit="patient")) for x in SITES}


def program(output, assets: dict, purpose: str = PURPOSE):
    """The cross-site program. Inputs are the hospitals' totals divided by the
    public bound, so each value is in [0, 1]."""
    A = assets

    def readmission_study(a: secret[Tensor[N], 0.0:1.0, A["a"]],
                          b: secret[Tensor[N], 0.0:1.0, A["b"]],
                          c: secret[Tensor[N], 0.0:1.0, A["c"]]):
        return output(a, b, c)

    return e.compile(readmission_study, purpose=purpose)


def dp_sum(privacy):
    return lambda a, b, c: e.secure_aggregate(
        a + b + c, to=research, minimum=3, colluding=1, clip=(0.0, 1.0),
        scale=SCALE, modulus_bits=40, privacy=privacy)


def budget_lines(model) -> list:
    return [l.strip() for l in model.privacy().splitlines() if l.strip().startswith("budget ")]


def cost(model) -> tuple:
    """(epsilon per release, releases the budget affords), from Encompute's own accounting."""
    m = re.search(r"one release costs epsilon ([\d.]+); the budget affords (\d+) release", model.privacy())
    return float(m.group(1)), int(m.group(2))


def noise_multiplier(model) -> float:
    return float(re.search(r"noise_multiplier ([\d.]+)", model.eir.splitlines()[-1]).group(1))


def refused(what: str, build) -> None:
    try:
        build()
    except e.EncomputeError as err:
        print(f"   {what}\n      REFUSED {err}")
        return
    raise SystemExit(f"UNEXPECTED: Encompute accepted: {what}")


# -- Part 2: the rounds, run by the release's command-line tool --------------

STAGES = [("/v1/join", "its public keys for this round, signed with its identity key"),
          ("/v1/shares", "shares of its mask seeds, each encrypted to one other hospital"),
          ("/v1/masked", "its 15 totals, masked"),
          ("/v1/consistency", "the list of hospitals still in the round, signed"),
          ("/v1/reveal", "the shares that let the coordinator remove the masks from the sum")]


def exact_assets() -> dict:
    """Step 9's agreement: the pooled totals may be released exactly. Same
    owners, readers and purpose as step 3, no privacy budget."""
    return {x: e.asset(f"counts-{x}", owner=hospital[x], readers=[research], purposes=[PURPOSE],
                       release="aggregate_only", kind="tensor") for x in SITES}


def exact_sum(a, b, c):
    # Scale = the public bound, so each hospital's total/bound is encoded as
    # the whole number itself: the round adds whole numbers, exactly.
    return e.secure_aggregate(a + b + c, to=research, minimum=3, colluding=1, clip=(0.0, 1.0),
                              scale=int(BOUND), modulus_bits=32)


def log_lines(text: str, *starts: str) -> list:
    return [l for l in text.splitlines() if l.startswith(starts)]


def privacy_entry(receipt: Path, asset: str) -> dict:
    return next(p for p in json.loads(receipt.read_text())["manifest"]["privacy"] if p["asset_id"] == asset)


def counts(values: list) -> list:
    """A released aggregate (each value is a sum of totals / bound) in counts."""
    return [v * BOUND for v in values]


def part2(cli: str, work: Path, totals: dict, exact: list, weak) -> None:
    shutil.rmtree(work, ignore_errors=True)  # fresh keys, state and ledgers on every run
    c = rounds.Consortium(cli, work, SITES)
    seq = 0

    def next_round(artifact, **kw):
        nonlocal seq
        seq += 1
        return seq, c.round(artifact, seq, **kw)

    # 9 ------------------------------------------------------------------------
    sa = program(exact_sum, exact_assets())
    sa_art = c.compile(sa.eir, "pooled-totals")
    step(9, "A secure-aggregation round across the three hospitals",
         "A different agreement from step 3: here the hospitals accept that the pooled totals are",
         "released exactly to the research team, with no noise (under step 3's policy Encompute",
         "refuses this, as step 4 shows). The program is compiled by the wheel and run by the",
         f"release's command-line tool ({Path(cli).name} {e.__version__}). Encompute's report on it:")
    indent([l for l in section(c.run("privacy", "explain", sa_art), "Aggregation boundary")
            if l.strip().startswith(("POLICY", "MECHANISM", "collusion", "encoding", "individual",
                                     "aggregate release"))])
    c.identities()
    for x in SITES:
        c.contribute(x, [v / BOUND for v in totals[x]])
    print("   Each hospital creates its signing key; the public keys form parties.json, which every")
    print("   party obtains out of band. A coordinator process (`encompute aggregate serve`) opens")
    print("   the round; each hospital's own process (`encompute aggregate join`) contributes. They")
    print("   run on this machine and talk on 127.0.0.1; a small local relay (demo/wire.py) passes")
    print("   every request a hospital sends to the coordinator unchanged, and records it.")
    n, r = next_round(sa_art, record=work / "wire.jsonl")
    if not r["released"]:
        raise SystemExit("the secure-aggregation round failed:\n" + r["log"] + "\n".join(r["joins"].values()))
    sent = rounds.wire_messages(work / "wire.jsonl")
    print("   What Hospital A sent to the coordinator, request by request (recorded by the relay):")
    for path, what in STAGES:
        k = sum(1 for p, party, _ in sent if p == path and party == "hospital-a")
        print(f"     {path:<16} {k} x {what}")
    assert {p for p, _, _ in sent} == {p for p, _ in STAGES}, "unexpected request"
    masked = {party[-1]: b["masked"] for p, party, b in sent if p == "/v1/masked"}
    print("   Hospital A's first five totals (I50 admissions, readmitted, bed-days; J44 admissions,")
    print("   readmitted), and what it sent for them:")
    print("     totals " + "".join(f"{v:>13.0f}" for v in totals["a"][:5]))
    print("     sent   " + "".join(f"{v:>13}" for v in masked["a"][:5]))
    for x in SITES:
        mine = set(rounds.numbers([b for _, party, b in sent if party == f"hospital-{x}"]))
        hits = [v for v in totals[x] if v in mine or v / BOUND in mine]
        print(f"   Hospital {x.upper()}'s 15 totals found anywhere in what it sent: {len(hits)}")
        assert not hits
    modulus = 1 << 32
    summed = [sum(masked[x][i] for x in SITES) % modulus for i in range(N)]
    print("   The three hospitals' masked vectors added together (mod 2^32), first five values:")
    print("            " + "".join(f"{v:>13}" for v in summed[:5]))
    print("   Still masked: the coordinator removes the remaining masks only with the shares the")
    print("   hospitals send in the last stage, and those unmask the sum, not any one hospital.")
    assert all(round(s) != round(v) for s, v in zip(summed, exact))
    print("   The coordinator's own log:")
    indent(log_lines(r["log"], "AGGREGATION", "Contributors", "Dropped", "Minimum", "Encoding"))
    agg = json.loads((work / r["out"]).read_text())
    pooled = counts(agg["values"])
    diff = max(abs(a - b) for a, b in zip(pooled, exact))
    print("   The released pooled totals, and the exact answer from the pooled synthetic records:")
    print(f"   {'Diagnosis':<28}{'admissions':>11}{'readmitted':>12}{'bed-days':>10}{'rate':>8}{'exact answer':>14}")
    for i, (code, name) in enumerate(synth.DIAGNOSES):
        adm, readm, days = pooled[3 * i: 3 * i + 3]
        same = all(abs(pooled[j] - exact[j]) < 0.5 for j in range(3 * i, 3 * i + 3))
        print(f"   {code + ' ' + name:<28}{adm:>11,.0f}{readm:>12,.0f}{days:>10,.0f}{readm / adm:>8.1%}"
              f"{'same' if same else 'DIFFERENT':>14}")
    print(f"   Largest difference over the 15 totals: {diff:.1e}  {'EXACT' if diff < 1e-6 else 'MISMATCH'}")
    assert diff < 1e-6
    seen = set(rounds.numbers(agg)) | set(rounds.numbers(json.loads((work / r["receipt"]).read_text())))
    seen |= {float(t) for t in r["log"].split() if re.fullmatch(r"-?\d+(\.\d+)?", t)}
    for x in SITES:
        hits = [v for v in totals[x] if v in seen or v / BOUND in seen]
        same = [f"{v:.0f}" for v in hits if v in exact]
        found = [v for v in hits if v not in exact]
        print(f"   Hospital {x.upper()}'s totals found in the coordinator's aggregate, receipt or log: {len(found)}")
        if same:
            print(f"     (not counting {', '.join(same)}: equal to a pooled total, by coincidence)")
        assert not found
    v = c.run("aggregate", "verify", r["receipt"], sa_art, "--parties", "parties.json",
              "--aggregate", r["out"])
    print("   `encompute aggregate verify` (anyone with the program and parties.json):")
    indent([l for l in v.splitlines() if "VERIFIED" in l])
    print("   What secure aggregation hides: each hospital's own totals, from the coordinator and")
    print("   from the other hospitals, as long as the coordinator colludes with at most one")
    print("   hospital. What it does not hide: the pooled totals. They are released exactly, and")
    print("   with three hospitals anyone who knows two hospitals' totals can subtract them to get")
    print("   the third. Use it where releasing the pooled totals is acceptable. It also does not")
    print("   prove the sum is right (a malicious coordinator can abort or report a wrong sum; the")
    print("   receipt is a signed claim), and it does not check what a hospital contributes.")

    # 10 -----------------------------------------------------------------------
    dp = program(dp_sum("strong"), contributions())
    dp_art = c.compile(dp.eir, "readmission-dp")
    step(10, "One differentially private release, with the privacy ledger",
         "Step 3's policy: each hospital's totals reach the research team only inside a noised",
         "aggregate, charged to its patient-level budget (epsilon 3, delta 1e-6). Step 3's program,",
         "compiled by the wheel, run by the command-line tool with a privacy ledger (`--ledger`).",
         "The coordinator charges every hospital's ledger before it draws the noise.")
    n, r = next_round(dp_art, ledger="ledger")
    if not r["released"]:
        raise SystemExit("the DP release failed:\n" + r["log"] + "\n".join(r["joins"].values()))
    first = counts(json.loads((work / r["out"]).read_text())["values"])
    pa = privacy_entry(work / r["receipt"], "totals-a")
    sd = math.sqrt(pa["sigma2"]) / SCALE * BOUND
    print(f"   {'Diagnosis':<28}{'admissions':>20}{'readmitted':>20}{'bed-days':>20}")
    print(f"   {'':<28}" + f"{'exact':>9}{'released':>11}" * 3)
    for i, (code, name) in enumerate(synth.DIAGNOSES):
        print(f"   {code + ' ' + name:<28}" + "".join(
            f"{exact[j]:>9,.0f}{first[j]:>11,.0f}" for j in range(3 * i, 3 * i + 3)))
    print(f"   Noise standard deviation on each released total: {sd:,.0f} (from the privacy receipt).")
    print(f"   The largest exact total is {max(exact):,.0f}. In 0.3.x the noise hides a whole hospital's")
    print("   contribution, so with three hospitals it swamps the answer; it becomes useful only")
    print("   with many sites, and per-patient bounds for statistics are not in the release.")
    print("   Hospital A's privacy receipt for this release (signed by the coordinator):")
    m = pa["mechanism"]
    print(f"     mechanism {m['kind']}, noise multiplier {m['noise_multiplier']}, unit {pa['unit']}; "
          f"epsilon this release {float(pa['epsilon_cost']):.3f},")
    print(f"     spent {float(pa['cumulative_epsilon']):.3f} of {pa['budget_epsilon']}; "
          f"ledger entry {pa['ledger_seq']}, ledger root {pa['ledger_root'][:16]}")
    print("   Hospital A's ledger (`encompute privacy budget --ledger ledger --asset totals-a`):")
    indent([l for l in c.run("privacy", "budget", "--ledger", "ledger", "--asset", "totals-a").splitlines()
            if l.strip() and not l.startswith(("PRIVACY BUDGET", "─"))])

    # 11 -----------------------------------------------------------------------
    step(11, "Spending the rest of the budget, and the refusals",
         "The research team keeps asking for the same release until the budget is spent. Each",
         "release is a new round with new hospital processes; the ledger carries the spend.")
    releases = [first]
    while True:
        n, r = next_round(dp_art, ledger="ledger")
        if not r["released"]:
            break
        releases.append(counts(json.loads((work / r["out"]).read_text())["values"]))
        p = privacy_entry(work / r["receipt"], "totals-a")
        print(f"   Release {len(releases):>2}  PERMITTED  epsilon this release {float(p['epsilon_cost']):.3f}, "
              f"spent {float(p['cumulative_epsilon']):.3f} of {p['budget_epsilon']}")
        assert len(releases) < 30
    denial = [l for l in r["log"].splitlines() if "ENC2201" in l]
    assert denial and not (work / f"aggregate-{n}.json").exists(), r["log"]
    print(f"   Release {len(releases) + 1:>2}  DENIED     {denial[0]}")
    print("   Hospital A's ledger now:")
    indent([l for l in c.run("privacy", "budget", "--ledger", "ledger", "--asset", "totals-a").splitlines()
            if l.strip().startswith(("Budget", "Consumed", "Remaining", "Ledger"))])
    mean = [statistics.fmean(rel[i] for rel in releases) for i in range(N)]
    worst = max(abs(a - b) for a, b in zip(mean, exact))
    print(f"   The average of all {len(releases)} releases is the best the research team can do with the")
    print(f"   whole budget: noise standard deviation {sd / math.sqrt(len(releases)):,.0f} per total, largest "
          f"error {worst:,.0f}.")
    print("   Still many times the totals.")
    wart = c.compile(weak.eir, "less-noise")
    n, r = next_round(wart, ledger="ledger-less-noise")
    deny = [l for l in r["log"].splitlines() if "ENC2201" in l]
    assert not r["released"] and deny, r["log"]
    print("   Step 8's follow-up with much less noise (multiplier 0.5), on a fresh ledger:")
    print(f"     DENIED  {deny[0]}")
    n, r = next_round(wart, ledger="ledger")
    deny = [l for l in r["log"].splitlines() if "ENC2202" in l]
    assert not r["released"] and deny, r["log"]
    print("   The same program against the study's ledger (its noise makes it another privacy")
    print("   policy, which cannot spend from this ledger):")
    print(f"     DENIED  {deny[0]}")
    n, r = next_round(dp_art, ledger="ledger-reset")
    deny = [l for l in r["joins"].get("a", "").splitlines() if "ENC2202" in l]
    assert not r["released"] and deny, r["log"] + "\n".join(r["joins"].values())
    print("   A coordinator restarted with an empty ledger, to get a new budget. Hospital A's process:")
    print(f"     REFUSED {deny[0]}")
    others = [x.upper() for x in SITES if x != "a" and "ENC2202" in r["joins"][x]]
    print("   Each hospital's state file keeps the last ledger checkpoint it saw. Also refused by: "
          + (", ".join(others) or "none"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None, help="the Encompute release run.sh installed")
    ap.add_argument("--out", default=str(HERE.parent / "out"))
    ap.add_argument("--cli", required=True, help="the release's encompute executable (run.sh unpacks it)")
    args = ap.parse_args()
    if args.version and e.__version__ != args.version:
        raise SystemExit(f"expected Encompute {args.version}, found {e.__version__}")

    print("SYNTHETIC DATA ONLY. Three simulated hospitals; every record is generated here from a")
    print("fixed seed. No real patient, hospital or dataset is involved, and no number below is a")
    print("clinical finding.")

    # 1 ------------------------------------------------------------------------
    rows = {x: synth.generate(x) for x in SITES}
    out = Path(args.out)
    for x in SITES:
        synth.write_csv(rows[x], out / f"hospital-{x}.csv")
    step(1, "Three simulated hospitals",
         f"Each hospital holds its own admissions table (seed {synth.SEED}). In a real study each",
         "table stays on its hospital's systems; here they are written to out/ so you can inspect them.")
    for x in SITES:
        print(f"   {synth.HOSPITALS[x]['name']}  {len(rows[x]):>5} admissions   out/hospital-{x}.csv")
    print("   Columns: " + ", ".join(synth.FIELDS) + ". First rows of Hospital A:")
    for r in rows["a"][:3]:
        print("     " + "  ".join(str(r[f]) for f in synth.FIELDS))

    # 2 ------------------------------------------------------------------------
    totals = {x: synth.local_totals(rows[x]) for x in SITES}
    step(2, "The research question, and what each hospital computes locally",
         "Question: the 30-day readmission rate and mean length of stay for each diagnosis,",
         "across all three hospitals. Each hospital computes 15 totals on its own records (for",
         "each diagnosis: admissions, readmissions, bed-days) and divides them by a public bound",
         f"({BOUND:,.0f}) agreed in advance, so each value is in [0, 1]. Neither the records nor",
         "these per-hospital totals are sent anywhere in the clear.")
    for x in SITES:
        norm = math.sqrt(sum(v * v for v in totals[x]))
        ok = "within the bound, nothing clipped" if norm <= BOUND else "ABOVE THE BOUND: would be clipped"
        print(f"   {synth.HOSPITALS[x]['name']}: 15 totals computed; size check {ok}")
        assert norm <= BOUND

    # 3 ------------------------------------------------------------------------
    assets = contributions()
    model = program(dp_sum("strong"), assets)
    report = model.privacy()
    step(3, "The policy, declared and checked by Encompute",
         "Parties: the research team and Hospitals A, B and C. Each hospital owns one asset, its",
         "15 totals: readable only by the research team, only inside an aggregate of all three",
         f"hospitals, only for \"{PURPOSE}\", and charged to a patient-level privacy budget the",
         "hospital sets (epsilon 3, delta 1e-6). The program sums the three with secure aggregation",
         "and adds differential-privacy noise at the \"strong\" level. Encompute's own report:")
    indent(section(report, "Aggregation boundary"))
    indent(section(report, "Differential privacy"))
    warn = next(l.strip() for l in report.splitlines() if "one patient is charged as if" in l)
    print("   Encompute also warns, for each hospital:")
    print("   | " + warn.replace("asset totals-a's", "the"))

    # 4 ------------------------------------------------------------------------
    step(4, "What the policy refuses at compile time",
         "Programs that would release a hospital's own totals, or an aggregate without noise,",
         "or use the data for another purpose, never compile:")
    refused("The research team asks for Hospital A's totals directly",
            lambda: program(lambda a, b, c: e.reveal(a, to=research), contributions()))
    refused("The research team asks for the exact sum, without noise",
            lambda: program(lambda a, b, c: e.reveal(a + b + c, to=research), contributions()))
    refused("The same aggregate, for a different purpose (\"marketing\")",
            lambda: program(dp_sum("strong"), contributions(), purpose="marketing"))

    # 5 ------------------------------------------------------------------------
    project = e.Project("readmission-study", parties=["research"] + [f"hospital-{x}" for x in SITES],
                        purpose=PURPOSE)
    data = [project.data(f"patients-{x}", owner=f"hospital-{x}", policy="private-training") for x in SITES]
    plan = project.plan(data=data, privacy="strong", unit="patient", to="research", dim=N)
    text = plan.explain()
    step(5, "Encompute's planner chooses the mechanisms",
         "Given only who owns what and the policy, the planner picks the protection, or refuses",
         "without weakening anything. (The planner's Project API calls each hospital's",
         "contribution an \"update\"; here it is the 15 totals.)")
    indent([text.splitlines()[1]] + section(text, "Selected mechanisms")[2:])
    indent(text.splitlines()[text.splitlines().index("RESULT"):][:2])

    # 6 ------------------------------------------------------------------------
    exact = [sum(totals[x][i] for x in SITES) for i in range(N)]
    scaled = [[v / BOUND for v in totals[x]] for x in SITES]
    reference = [v * BOUND for v in model.run(*scaled, mode="clear")]
    worst = max(abs(r - x) for r, x in zip(reference, exact))
    step(6, "Checking the program on the synthetic data",
         "Before the hospitals approve a program they can check it computes what it says. Only",
         "this demo can do this, because it generated all three datasets: Encompute's plaintext",
         "reference run of the program (no noise, no protection; mode \"clear\") against the",
         "totals computed directly from the pooled records.")
    print(f"   Largest difference over the 15 totals: {worst:.2e}  {'MATCH' if worst < 1e-6 else 'MISMATCH'}")
    assert worst < 1e-6

    # 7 ------------------------------------------------------------------------
    step(7, "The answer: exact, and what the private release would carry",
         "Exact answer from the pooled synthetic records (only the demo can compute this):")
    print(f"   {'Diagnosis':<28}{'admissions':>11}{'readmitted':>12}{'rate':>8}{'mean stay':>11}")
    for i, (code, name) in enumerate(synth.DIAGNOSES):
        adm, readm, days = exact[3 * i: 3 * i + 3]
        print(f"   {code + ' ' + name:<28}{adm:>11,.0f}{readm:>12,.0f}{readm / adm:>8.1%}{days / adm:>9.2f} d")
    print("   Part 2 runs the rounds with the release's command-line tool: step 9 releases these")
    print("   totals exactly under a different agreement, step 10 releases them with noise.")
    print("   What the declared mechanism implies (Encompute's noise multiplier and budget")
    print("   accounting; the conversion to counts by this demo): the noise on each released")
    print("   total has standard deviation noise_multiplier x clip_norm (1) x the public bound.")
    largest = max(exact)
    print(f"   {'level':<10}{'noise mult.':>12}{'epsilon/release':>17}{'releases':>10}{'noise sd per total':>20}")
    for level in ("standard", "strong", "maximum"):
        m = program(dp_sum(level), contributions())
        z = noise_multiplier(m)
        eps, n = cost(m)
        print(f"   {level:<10}{z:>12.1f}{eps:>17.3f}{n:>10}{z * BOUND:>20,.0f}")
    print(f"   The largest exact total is {largest:,.0f}. At every named level the noise is many times")
    print("   larger than the totals, so one release would not answer the question. The reason is the")
    print("   warning in step 3: the release clips each hospital's whole contribution, not each")
    print("   patient, so one patient is charged as if they could change a hospital's entire total.")
    print("   Per-patient clipping exists in this release only for DP-SGD model fine-tuning.")

    # 8 ------------------------------------------------------------------------
    eps, n = cost(model)
    weak = program(dp_sum(e.DiscreteGaussian(1.0, 0.5)), contributions())
    weak_eps, weak_n = cost(weak)
    step(8, "The privacy budget",
         "Each hospital's budget is declared in its asset policy. Encompute's accounting (zCDP,",
         "composed across releases):")
    for l in budget_lines(model):
        print("   " + l)
    print(f"   A follow-up query with much less noise (noise multiplier 0.5) would cost epsilon {weak_eps:.1f}")
    print(f"   per release; Encompute's accounting: the budget affords {weak_n} such releases. Encompute")
    print("   compiles that program; the refusal happens at run time, when the coordinator checks")
    print("   the release against its privacy ledger. Step 11 runs it.")

    # 9-11 ---------------------------------------------------------------------
    part2(args.cli, Path(args.out) / "consortium", totals, exact, weak)

    # 12 -----------------------------------------------------------------------
    step(12, "Summary",
         f"Shown, with Encompute {e.__version__} (the release's Python wheel and its command-line tool):",
         "  - synthetic admissions for three simulated hospitals, generated from a fixed seed;",
         "  - a policy under which each hospital's totals reach the research team only inside a",
         "    noised aggregate of all three, checked by Encompute's compiler;",
         "  - refusals at compile time: one hospital's totals, an un-noised sum, another purpose;",
         "  - the planner selecting secure aggregation (threshold 3, one colluder) with DP;",
         "  - a secure-aggregation round across three hospital processes: each sent only masked",
         "    values, and the pooled totals came out exactly equal to the pooled answer;",
         "  - one differentially private release, its signed privacy receipt and ledger entry,",
         "    the rest of the budget spent, and the over-budget release refused (ENC2201), as was",
         "    a coordinator with a reset ledger (ENC2202);",
         "  - the honest limit: at this release's privacy bounds the noise is far larger than the",
         "    totals, even averaged over every release the budget allows.",
         "Not shown:",
         "  - useful private accuracy: the release bounds each hospital's whole contribution, not",
         "    each patient, so with three hospitals the noise swamps the answer; per-patient",
         "    bounds for statistics are not in the release;",
         "  - attestation: no TEE is used; the coordinator is not attested and is trusted to add",
         "    the noise (central DP: it sees the exact sum before noise);",
         "  - separate machines: all processes run on this machine, talking on 127.0.0.1.",
         "Limits from the release's KNOWN_LIMITATIONS that apply: secure aggregation does not",
         "guarantee a correct aggregate (a malicious coordinator can abort or report a wrong sum);",
         "budgets cover releases through Encompute only; a patient held by several hospitals is",
         "protected only at group level; the privacy unit is what each hospital declares.",
         "SYNTHETIC DATA ONLY: these numbers describe no real hospital or patient.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
