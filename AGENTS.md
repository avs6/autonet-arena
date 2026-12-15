# Rules for coding agents working in this repo

The design is `plan-v4.md`. These rules apply to every change.

1. Replace, don't add. If you create a module that does what an existing module does, delete
   the old module in the same change. List deleted files in your summary.
2. No new environment-variable feature flags. Configuration goes in `anl4/config.py`.
3. No new test file unless the work item names it. Do not write tests that only check a mock
   was called. pytest stays at about 30 tests of pure logic; lab behaviour is proven by
   `python -m anl4 acceptance`.
4. No hard-coded entity IDs, city names, IMSI ranges or IP offsets outside
   `anl4/topology/generator.py`, `anl4/topology/cities.py` and `topologies/*.yaml`.
5. An injected fault must never write to the incident store, the symptom stream, or anything
   a harness can read. Only telemetry can open an incident.
6. Finish with: files changed, files deleted, test count before/after, and the exact command
   you ran to verify.
