# Code validation, governance and automated testing

![Code governance architecture](images/code-governance.png)

Inciflow now supports a reviewer-controlled code assurance workflow alongside issue operations. It is a portfolio demonstration of **bounded Python function validation**, not a general-purpose Python sandbox, automated PR repair, or production SAST scanner.

## How to use

Install the extension in the existing repository, stop the API, and apply the single additive migration:

```powershell
.\.venv\Scripts\Activate.ps1
python -m alembic -c .\alembic.ini upgrade head
python -m uvicorn inciflow.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/code-validation>. Authenticate with the existing reviewer token. Click **Load sample**, optionally **Generate with Groq** to replace the code with a model-drafted function, inspect the generated proposal, then click **Validate & run tests**. Expected outcomes remain independent and editable by the reviewer. A passing run becomes eligible for review; approval is bound to the SHA-256 of source, cases, result and linked issue.

For issue-linked work, open an issue in the existing dashboard and click **Validate code proposal**. The link fills the optional issue UUID. Clicking Generate with Groq sends the entered task and bounded issue excerpt to Groq; only use data you are authorized to share. The source is never automatically posted to GitHub, committed, or deployed.

## What the engine evaluates

The policy accepts a single function with up to eight unannotated plain parameters; scalars only (finite numbers, strings, Boolean, null), single local-variable assignments, conditions, return, basic arithmetic/comparison/boolean logic and explicitly implemented abs, round, min, max and len. Source, AST nodes, test count, steps, intermediate numeric/string values and output are bounded. Imports, network/file access, attributes, loops, dynamic calls, recursion, classes, collection construction, and arbitrary execution are prohibited. It never uses exec/eval or imports submitted source; a purpose-built evaluator traverses permitted AST nodes. Results reflect this interpreter, not arbitrary native Python runtime semantics. Float comparison uses a small tolerance; integers compare exactly.

Blocked and failed artifacts cannot be approved. Passed means **only** that policy and provided cases passed, not that a function is generally correct or secure. Source labels are provenance declarations, not cryptographic attestations from Groq. New source or cases require a new run and review. Reviewer identity is the existing single local operator. The hash is a tamper-detection check, not a cryptographic signature or immutable external audit ledger.

## Repository automated testing

The existing unit test suite is retained. The new regression suite covers policy rejection, incorrect output, conditional logic, numeric limits, no-empty-oracle behavior, safe arithmetic error handling, and successful cases.

```powershell
python -m unittest discover -s tests/unit -p test_code_validation.py
```

The GitHub Actions quality workflow on existing master runs syntax checks and all unit tests on push or pull request. It uses a GitHub-hosted runner, read-only contents permission, does not use API/environment secrets and does not run on pull_request_target. The XML report is retained as a workflow artifact. CI does not require a PostgreSQL server for the mocked unit suite; existing database integration tests are not part of this gate. Protect master with a required status check if you later configure repository policy; the workflow itself does not enforce branch protection. Do not give untrusted PR tests privileged secrets or persistent credentials.

## Observability and limitations

Dashboard counts reflect persisted code validation runs (not all GitHub issues). Validation timings measure the bounded interpreter, not native runtime or code performance. Groq proposal latency/token metadata is recorded in audit events. The existing issue operations workflow and n8n triggers are unchanged.

Full migration and browser integration must be checked in your local running stack; no live Groq request or GitHub Actions result is claimed until executed. Code review never grants automatic deployment permission.
