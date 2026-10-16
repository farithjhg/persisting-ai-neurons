# Plan

Task type: **refactor** (see the protocol's table). The reviewer judges that there is no behaviour change, that the
diff is structural only, and that the public API is unchanged.

## Step 1: the `neurons` package
- What: `git mv` graph.py, store.py and privacy.py into `neurons/`; `neurons/__init__.py` exports the brain's
  public names; `waiter_brain/graph.py`, `store.py` and `privacy.py` become aliases
  (`sys.modules[__name__] = neurons.<module>`), so every existing import and patch reaches the same module object.
- Files: `neurons/__init__.py`, `neurons/graph.py`, `neurons/store.py`, `neurons/privacy.py`,
  `waiter_brain/graph.py`, `waiter_brain/store.py`, `waiter_brain/privacy.py`
- Verify: before, `python3 -c "import neurons"` fails; after, `cmp` against Base for the three files, a check that
  `waiter_brain.graph is neurons.graph` (and store, privacy), and the full suite: 193 tests OK.

## Step 2: `waiter_brain/__init__.py` stops importing the waiter; `pyproject.toml`
- What: the package entry imports `Graph`, `open_brain` and the layers from `neurons`; `Waiter`, `Reply` and
  `VisitClosed` resolve on first access through a module `__getattr__`; `__all__` unchanged. `pyproject.toml`
  packages `neurons` only (setuptools), no dependencies.
- Files: `waiter_brain/__init__.py`, `pyproject.toml`
- Verify: before, importing `waiter_brain.graph` loads `waiter_brain.waiter` (shown); after, it doesn't;
  `from waiter_brain import Waiter, Reply, VisitClosed` gives the same objects as `waiter_brain.waiter`;
  `tomllib` parses the file; full suite 193 OK.

## Step 3: brain tests on a fake domain
- What: `tests/brain/` with tests built on a library domain (books, authors, borrowings; no dishes, no `Waiter`):
  graph CRUD and refusals, layers, reinforce/clamp/decay, paths, replay rebuilding an identical brain, restart
  without duplication, torn final line ignored, compaction, cold storage round trip, masking of cards, phones and
  emails; plus `test_imports.py`: every import in `neurons/` is the standard library or `neurons` itself, and
  importing `neurons` in a fresh process loads no `waiter_brain` module. `.gitignore`: `brain/` → `/brain/`.
- Files: `tests/brain/__init__.py`, `tests/brain/test_*.py`, `.gitignore`
- Verify: the import check is seen failing by temporarily adding `import waiter_brain` to `neurons/graph.py`
  (output pasted in STATUS.md), then reverted; `python3 -m unittest discover -s tests/brain -t tests` OK; full
  suite OK.

## Step 4: documentation
- What: README test counts and project layout (`neurons/` and `tests/brain/`).
- Files: `README.md`
- Verify: `bash .harness/dod.sh` green.

## Final
Reviewer on the full diff against Base: structural only, public API unchanged, every AC met; `bash .harness/dod.sh`
green.
