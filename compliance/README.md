# License compliance

| File | What it is | Edited by |
|---|---|---|
| [AUDIT.md](AUDIT.md) | What was found, and what is still open | hand |
| [policy.yaml](policy.yaml) | Which licenses are allowed, and the known exceptions | hand |
| [curations.json](curations.json) | Corrections to registry data, one package version each | hand |
| [components.json](components.json) | Models, and libraries inside other packages | hand |
| [sbom.cdx.json](sbom.cdx.json) | SBOM of the source: both lockfiles and the above (CycloneDX 1.6) | script |
| [licenses/](licenses) | License texts that packages leave out | hand |
| [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) | Notices for readers | hand; its two tables by script |

`client/dist/THIRD_PARTY_LICENSES.txt` is written by the client's build, from what esbuild
says it put in `app.js`.

## Commands

They need Docker, `jq`, `curl` and the network. The first two take a few seconds.

```bash
scripts/licenses.sh check          # what CI runs on a pull request
scripts/licenses.sh update         # after any change to a lockfile or to a file above
scripts/licenses.sh image IMAGE    # check a built image; writes image.cdx.json
scripts/licenses.sh upstream       # has a model's or project's license changed?
```

## The policy

This project is GPL-3.0, so a dependency's license must be compatible with GPL-3.0. The
policy is a list of allowed licenses: anything else fails, and so does a package with no
license. `GPL-2.0-only`, AGPL, SSPL, BUSL, non-commercial and proprietary licenses are not
on it.

`ignore-packages` holds the packages whose terms are not on the list and that are kept
anyway. Their vendors permit redistribution, on conditions that the audit lists, with the
one question still open. Being on the list is not proof of a violation, nor legal
clearance. Without it CI could never pass; with it, CI fails only on something new.

## When a check fails

| Message | What to do |
|---|---|
| `DENIED … no license found` | Open the package. Record its license in `curations.json`, with where you saw it. |
| `DENIED …` and a loose name, such as `BSD` | The same. If the name can mean only one license, add an alias. |
| `DENIED …` and a real license | Do not merge it. Find another package or version. If the license is compatible with GPL-3.0, propose adding it to `policy.yaml`. |
| `no longer locked at that version` | A package someone had opened was upgraded. Open the new version: what does it bundle now? Then change the version in the file it names. |
| The SBOM or notices differ | Run `scripts/licenses.sh update`, read the diff, commit it. On a pull request the failed run also has it as `licenses.patch`. |
| `MISSING license text` | Put the text from the package's repository, at the same version, in `licenses/NAME.txt`. |
| `CHANGED` in the weekly watch | Read the new license. What is already pinned keeps the license it came with, but do not upgrade until it is understood. Then update `pva:watch`. |

A Dependabot pull request fails here until its SBOM is updated. That is on purpose: someone
sees each license change. It takes one command.

## What runs in CI

| When | What | Where |
|---|---|---|
| Every pull request, and `master` | Policy, hand-kept facts, SBOM and notices | `licenses.yml` |
| Every image build: pull requests, `master`, releases | License files present, policy on the installed Python packages, SBOM kept as an artifact | `.github/actions/image`. A release is not pushed if it fails. |
| Every Monday | The first check again, and the models' and projects' pages. Opens or updates one issue. | `license-watch.yml` |
| Every pull request | Known vulnerabilities in changed dependencies | `dependency-review.yml`, as before |

**Permissions:** read-only, except that the weekly report job may write issues. No secrets,
and no third-party actions: the tools run from container images pinned by digest.
**Cost:** nothing on a public repository. It adds under a minute to a pull request and a few
minutes to each image build.

To stop a merge when the policy fails, add `policy` to the required checks of `master`, in
the repository's settings.

## Why these tools

Compared on 2026-12-29, for a small public repository with `uv.lock`, `package-lock.json`,
model files and two large images.

| Tool | Verdict |
|---|---|
| [Syft](https://github.com/anchore/syft) and [Grant](https://github.com/anchore/grant) | **Used.** They read both lockfiles and images, need no install of the 3 GB environment, fail on a missing license, and cover SBOM and policy with one pair. |
| [Dependency Review](https://github.com/actions/dependency-review-action) | **Kept for vulnerabilities only.** It sees changes, not the whole tree, and its documentation says that when it finds no license "the action won't fail". Its license list would repeat Grant's with weaker rules. |
| [OSS Review Toolkit](https://github.com/oss-review-toolkit/ort) | **Not used.** The most complete, with curations and a rules engine. It has analyzers for pip, Pipenv and Poetry but none for `uv.lock`, and it needs a JVM, a rules file in Kotlin and long scans. Worth another look if this grows to several products. |
| [ScanCode](https://github.com/aboutcode-org/scancode-toolkit) | **Used once, by hand.** The best at finding copied code. Too slow and noisy for each pull request. Run it again after importing outside code: `uvx --python 3.12 --from scancode-toolkit==33.0.0 scancode -cl --json-pp out.json DIR`. |
| Trivy | **Not used.** It overlaps with Syft and Grant. Its release and GitHub Actions were [compromised in March 2026](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23). |
| `pip-licenses`, `cyclonedx-py`, `npm sbom` | **Not used.** One ecosystem each, and the Python ones need everything installed. |

`curations.json` is the idea ORT and ClearlyDefined use. `scripts/licenses.sh` only
connects the tools; it does not detect licenses itself.

## What this does not tell you

- **A passing check is not legal clearance.** It means nothing new broke the policy.
- The tools believe what packages say. They called `av` BSD and `ctranslate2` MIT. Only the
  hand-kept files know better, and only for packages someone opened.
- System packages in the images are in the SBOM but not judged: Debian lists every license
  of every source file, so an allow list cannot work on them. That includes the Python
  packages Ubuntu installs in the AMD image.
- Models are pinned and their license labels watched, but nothing reads their terms.
  Provider terms are not watched at all.
- The check needs PyPI and Docker Hub. An outage fails it; run it again.
- Dependabot does not update the two tools. Their versions are at the top of
  `scripts/licenses.sh`.
- An image's SBOM is kept 90 days as a workflow artifact, and not signed. Make another from
  the image at any time with `scripts/licenses.sh image`.
