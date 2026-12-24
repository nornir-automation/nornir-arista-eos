# Publish a release

Publishing a GitHub release uploads the package to [PyPI](https://pypi.org/project/nornir-arista-eos/). Maintainers do not build or upload the package by hand.

## Release steps

1. Open a pull request that sets `version` in `pyproject.toml`, refreshes `uv.lock` with `uv lock` and dates the release section of `CHANGELOG.md`. Merge it into `main`.
2. Create a GitHub release that targets `main`, with a tag named `v` followed by that version, for example `v0.1.0`. Mark alpha, beta and release-candidate versions as pre-releases.
3. Publishing the release starts the `Release` workflow (`.github/workflows/release.yml`). The workflow:
   - stops with an error if the tag, without its `v`, differs from the version in `pyproject.toml`
   - builds the sdist and the wheel, and imports the wheel in a clean environment
   - uploads both files to PyPI through the `pypi` GitHub environment, using PyPI trusted publishing, so no PyPI token is stored in GitHub
4. If the `pypi` environment has required reviewers, one of them approves the `Publish to PyPI` job.

## When the workflow fails

- For a temporary problem before the upload, re-run the workflow from the Actions tab.
- If the fix needs a change to the repository, merge the fix, delete the release and its tag, then create them again so that the tag points at the fixed commit.
- PyPI never accepts the same version twice. A fix after a successful upload needs a new version.

## One-time setup

1. On PyPI, add a GitHub trusted publisher. Before the first release the project does not exist, so add a pending publisher from the [account publishing page](https://pypi.org/manage/account/publishing/). Use these values:

   | Field | Value |
   |-------|-------|
   | PyPI project name | `nornir-arista-eos` |
   | Owner | `nornir-automation` |
   | Repository name | `nornir-arista-eos` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

2. In the GitHub repository, open Settings → Environments and create the environment `pypi`. Optional: add required reviewers, and allow deployments only from tags that match `v*`.
