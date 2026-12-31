# How pull requests get merged

`main` is protected: nothing lands on it except through a pull request that meets all of the rules below.
Publishing a release (tag + making the draft public) stays a separate, manual decision by the owner.

## 1. Required checks (enforced by GitHub)

| check | what it does |
|---|---|
| **guard** | File rules, run from `main`'s own copy so a pull request can't change them: no `data/`, `.env`, `dist/`, `build/`, archives, executables, feed samples or screenshots (other players' names), no file over 1 MB, no line that looks like a key or token or a personal folder path. Changes to `.github/`, `packaging/`, `pyproject.toml`, `uv.lock` or `LICENSE` also need the **owner-ok** label. |
| **tests** | The full test suite on Windows with the locked dependencies, plus an import check of every module. |

The branch must also be **up to date with `main`** before it merges, so the tests ran on exactly what lands.
After a merge, `ci` builds the real `hexplan.exe`, runs its self-test, and keeps the zip as a workflow artifact
for 5 days.

## 2. Review (done by the reviewer before auto-merge is turned on)

Both agents push as the same GitHub account, so GitHub's "approval" can't be used. Instead, a pull request is
merged only after the reviewer has read the whole diff and turned on auto-merge
(`gh pr merge N --auto --squash`); GitHub then merges it once the checks pass. The reviewer checks:

- **Useful and correct**: it fixes a real problem or adds something wanted, and the claim holds (where it can,
  the new test fails on `main` and passes on the branch). No change in behaviour that the description doesn't
  mention.
- **Tests**: new behaviour has a test; nothing was weakened or deleted to make the suite pass.
- **Privacy**: nothing about the player or other players leaves the computer or enters the repo; any new
  network request is to a source already listed in PRIVACY.md (or PRIVACY.md is updated), with the generic
  `hexplan-research` User-Agent.
- **Data terms**: credits stay ("Data: AramMeta", "Data: arammayhem.com"); no republished statistics tables or
  Mayhem win rates.
- **Text**: anything the player reads exists in English, Simplified and Traditional Chinese.
- **Scope**: one problem per pull request; no unrelated rewrites.

A pull request that fails a point gets a review comment saying what to change, or is closed with the reason.
The **owner-ok** label is added only by the reviewer, after reading the files it covers.

## 3. Writing a pull request

- Branch from the latest `main`; one problem per branch.
- In the description: the problem (with evidence), the fix, tests run and *not* run (Windows, a real game), and
  how to check it in a game.
- Don't edit `CHANGELOG.md`; entries are written when a release is prepared, so parallel pull requests don't
  conflict on it.
- Merges are squash merges; the branch is deleted afterwards.
