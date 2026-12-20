"""Check that selected bad implementations fail their own AnTT contracts."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from support import ROOT


# Match the failed obligation by name. A syntax error or a tool failure
# should never count as a successful negative test.
MUTATIONS = [
    ("bounds", "prefer_route", "best == 0 && writers < incumbent", "writers < incumbent"),
    ("bounds", "admit_handoff", "target - mean < mean / 2", "target - mean <= mean / 2"),
    ("bounds", "two_digits", "a < 49 || a > 57", "a < 48 || a > 57"),
    ("bounds", "bulk_end", "size > available - start - 2", "size > available - start - 1"),
    ("bounds", "mset_pairs", "argc < 3 || argc % 2 == 0", "argc < 3"),
    ("bounds", "may_set", "if nx { !present }", "if nx { present }"),
    ("bounds", "write_end", "size > 1048576 - offset", "size >= 1048576 - offset"),
    ("bounds", "poll_window", "previous >= 64", "previous > 65"),
    ("bounds", "poll_credit", "else { remaining - 1 }", "else { remaining }"),
    ("bounds", "poll_credit", "if next > 32", "if next > 33"),
    ("kv", "put", "overwrite(bytes, data);", "bytes.clear();"),
    ("kv", "put", "*value = Value::Bytes(data.to_vec());",
     "if let Value::Hash(_) = value { return; } *value = Value::Bytes(data.to_vec());"),
    ("kv", "add_member", "if members.contains_key(name) { return false; }",
     "if members.contains_key(name) { return true; }"),
    ("kv", "put_list", "rows.insert(key.to_vec(), Value::List(Box::new(items)));",
     "rows.insert(key.to_vec(), Value::Bytes(Vec::new()));"),
    ("kv", "push", "items.push_front(data.to_vec());", "items.push_back(data.to_vec());"),
    ("kv", "pop", "if left { items.pop_front() }", "if left { items.pop_back() }"),
    ("kv", "put_set", "rows.insert(key.to_vec(), Value::Set(Box::new(members)));",
     "rows.insert(key.to_vec(), Value::Bytes(Vec::new()));"),
    ("kv", "put_hash", "rows.insert(key.to_vec(), Value::Hash(Box::new(fields)));",
     "rows.insert(key.to_vec(), Value::Bytes(Vec::new()));"),
    ("kv", "put_field", "overwrite(value, data);\n        return false;", "overwrite(value, data);\n        return true;"),
    ("kv", "overwrite", "value.as_mut_slice().copy_from_slice(data);", "value.clear();"),
    ("kv", "overwrite", "data.clone_into(value);", "value.clear();"),
]


SHORT_MUTATIONS = [
    ("kv", "put_short", "*value = Value::Short(packed);", "*value = Value::Short([0u8; 24]);"),
    ("kv", "put_short", "rows.insert(key.to_vec(), Value::Short(packed));", ""),
    ("kv", "put", "*value = Value::Bytes(data.to_vec());",
     "if let Value::Short(_) = value { return; } *value = Value::Bytes(data.to_vec());"),
]


# Each mutation must reach the proof obligation on the named method.
BURST_MUTATIONS = [
    ("bounds", "poll_burst", "if hit || ready > 1", "if ready > 1"),
    ("bounds", "poll_burst", "misses >= 31", "misses >= 30"),
    ("bounds", "poll_burst", "return (96, 0);", "return (97, 0);"),
]


RATE_MUTATIONS = [
    ("bounds", "poll_rate", "old * 7 + 39", "old * 7 + 32"),
    ("bounds", "poll_rate", "else { old * 7 / 8 }", "else { old }"),
    ("bounds", "poll_rate", "(40 + next, next)", "(41 + next, next)"),
]

RATE64_MUTATIONS = [
    ("bounds", "poll_rate64", "(64 + next / 2, next)", "(64 + next, next)"),
]


STAGE_MUTATIONS = [
    ("bounds", "poll_stage", "if !hit || ready > 1", "if ready > 1"),
    ("bounds", "poll_stage", "if !hit || ready > 1", "if !hit"),
    ("bounds", "poll_stage", "80 + next / 4", "80 + next / 2"),
    ("bounds", "poll_stage", "else { (short, next) }", "else { (96, next) }"),
]


GAP_MUTATIONS = [
    ("bounds", "poll_gap", "if probes == 1", "if probes == 0"),
    ("bounds", "poll_gap", "(48, next)", "(49, next)"),
    ("bounds", "poll_gap", "(1, next)", "(1, 0)"),
]


BLOCK_MUTATIONS = [
    ("lib", "from_full", "middle.push_back(items);", "middle.push_back(Block::new());"),
    ("lib", "promote", "Blocks::from_full(items)", "Blocks::new()"),
    ("lib", "push", "if left { q.push_front(data);", "if left { q.push_back(data);"),
    ("lib", "push_front", "self.middle.push_front(", "self.middle.push_back("),
    ("lib", "push_back", "self.middle.push_back(", "self.middle.push_front("),
    ("lib", "remove_front", "self.middle.pop_front().unwrap()", "self.middle.pop_back().unwrap()"),
    ("lib", "remove_back", "pull_back(&mut self.middle)", "self.middle.pop_front().unwrap()"),
    ("lib", "pop_front", "Some(self.remove_front())", "Some(self.remove_back())"),
    ("lib", "pop_back", "Some(self.remove_back())", "Some(self.remove_front())"),
    ("lib", "at", "q[offset].as_slice()", "q[0].as_slice()"),
    ("lib", "chunk", "rest % WIDTH", "rest % (WIDTH - 1)"),
    ("lib", "chunk", "rest - self.middle.len() * WIDTH", "0"),
    ("lib", "len", "        self.count\n", "        self.first.len()\n"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--burst", action="store_true", help="check the sampled polling policy")
    mode.add_argument("--rate", action="store_true", help="check hit-rate scoring and the short window")
    mode.add_argument("--rate64", action="store_true", help="check the longer hit-rate window")
    mode.add_argument("--stage", action="store_true", help="check sampling, batch and both follow-up budgets")
    mode.add_argument("--gap", action="store_true", help="check cold, long and sample counter transitions")
    mode.add_argument("--blocks", action="store_true", help="test the verified block list library")
    mode.add_argument("--short-values", action="store_true", help="apply the packed-value prototype and test its three write cases")
    parser.add_argument("--put-only", action="store_true", help="only check mutations of kv.put in the selected layout")
    args = parser.parse_args()
    if (args.blocks or args.burst or args.rate or args.rate64 or args.stage or args.gap) and args.put_only:
        parser.error("--put-only expects a kv layout")
    rattle = (ROOT / os.environ.get("RATTLE_DIR", "../../rattle/rattle")).resolve()
    bazel = Path(os.environ.get("BAZEL", rattle / "build/bazel"))
    executable = bazel.resolve() if bazel.is_file() else "bazel"
    # A separate package protects the working sources and reuses the
    # already checked standard library in this workspace's Bazel cache.
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="mutation_") as tmp:
        work = Path(tmp)
        source = ROOT / "experiments/blocks" if args.blocks else ROOT
        shutil.copy2(source / "BUILD.bazel", work)
        for name in ["proofs", "src", "specs"]:
            if (source / name).is_dir():
                shutil.copytree(source / name, work / name)
        patches = ["tests/short-values.patch"] if args.short_values else []
        polling = ("burst", "gap") if args.gap else ("burst", "rate", "rate64", "stage")
        for i, policy in enumerate(polling):
            if getattr(args, policy):
                patches.extend(f"experiments/polling/{name}.patch" for name in polling[:i + 1])
                break
        for patch in patches:
            subprocess.run(["git", "apply", "--directory", work.relative_to(ROOT),
                            ROOT / patch], cwd=ROOT, check=True)
        name = "blocklist" if args.blocks else "rattlekv"
        target = f"//build/{work.name}:{name}"
        build = [executable, "build", f"--override_module=rattle={rattle}", target]
        subprocess.run(build, cwd=ROOT, check=True)
        mutations = MUTATIONS
        if args.blocks:
            mutations = BLOCK_MUTATIONS
        elif args.short_values:
            mutations = SHORT_MUTATIONS
        elif args.burst:
            mutations = BURST_MUTATIONS
        elif args.rate:
            mutations = RATE_MUTATIONS
        elif args.rate64:
            mutations = RATE64_MUTATIONS
        elif args.stage:
            mutations = STAGE_MUTATIONS
        elif args.gap:
            mutations = GAP_MUTATIONS
        if args.put_only:
            mutations = [m for m in mutations if m[:2] == ("kv", "put")]
            if not mutations:
                raise ValueError("no kv.put mutations")
        for module, function, before, after in mutations:
            path = work / "src" / f"{module}.rt"
            original = path.read_text()
            if original.count(before) != 1:
                raise ValueError(f"Update mutation for {module}.{function}")
            path.write_text(original.replace(before, after))
            result = subprocess.run(build, cwd=ROOT, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            path.write_text(original)
            prefix = module
            if args.blocks:
                prefix = "impl-Hybrid" if function in ("promote", "push") else "impl-Blocks"
            diagnostic = f"error: `{prefix}-{function}` has goals that its tactic doesn't prove"
            if result.returncode == 0 or diagnostic not in result.stdout:
                raise AssertionError(f"Expected {diagnostic}\n{result.stdout}")
            print(f"PASS rejected mutation in {module}.{function}", flush=True)


if __name__ == "__main__":
    main()
