# Updates and rollback

## Repository setup

Use main as the protected default branch. Require review of workflow and dependency changes, restrict release tag creation and disallow tag deletion or rewriting. Allow Actions to create pull requests under repository Actions settings. Reserve automation/upstream for the bot, which replaces its own proposals with a lease. Enable Dependabot for weekly pip, Docker and Actions checks.

Create a GitHub environment named production. Limit deployments to main, select required reviewers, prevent self-review and disable bypass where available. Verify the rules are active before the first release. Environment protection depends on account plan and repository visibility. Without a configured reviewer gate a manual workflow dispatch is the only human approval. Never treat an automatically created environment as protected.

## Monitoring

upstream.json records a full default-branch commit and the latest stable release label from Gl0ttis/ps5-blu-point. They are independent observations. A release tag can point to a different revision. The dashboard compares metadata at startup and hourly when enabled. No code or binaries are imported. A network failure leaves the last observation visible with a warning.

Every six hours or on manual dispatch, Check upstream reads GitHub metadata. A changed commit or release generates a comparison link, release information and commit counts when available, increments the patch VERSION and tests a candidate before creating or refreshing a PR. Review the comparison and release independently, especially rewritten histories. GITHUB_TOKEN events may suppress downstream workflows. The sync job runs its own checks before pushing. If required PR checks are pending, a maintainer can push a reviewed commit to the proposal branch to trigger CI. Merge alone never publishes an image.

## Publish

1. Check VERSION is an unused semantic version and update .env.example and the Compose fallback for the desired new-install default in a reviewed change. Existing .env files keep their selection. Verify the pin, tests and build logs.
2. Dispatch Publish approved release on main with its full reviewed SHA. A mismatch skips the job. The workflow tests the manager, builds and smoke-tests an amd64 candidate, and saves the tested image as a short-lived artifact.
3. Review the exact revision and candidate results in the production environment. After approval the job loads that artifact, creates a vX.Y.Z Git tag, pushes ghcr.io/owner/ps5-blu-point-server:X.Y.Z and creates a release with its immutable digest. Only this manually dispatched stable release path also advances latest. Production deployments should stay on an approved digest. Grant the repository write access to its GHCR package. For anonymous pulls make the package public only if intentionally distributing it.
4. If publication fails after tagging, investigate registry access and inspect the tag and package. Use a fresh reviewed patch version for a retry. Preserve existing tags.

## Deploy or roll back

Save .env securely, record the current image digest and take a cold volume copy per DEPLOYMENT.md. Set MANAGER_IMAGE in .env to the approved digest reference from the release. Run the following.

```bash
docker compose pull manager
docker compose up -d --no-build manager
docker compose ps
curl -fsS http://127.0.0.1:8787/health
```

Verify sign-in, settings and the archive. To revert, restore the previous digest in .env and repeat. If a future database change is incompatible, stop the service and recover the matching pre-upgrade cold backup into a fresh project volume. Keep the failed volume for investigation. Avoid unattended image updaters.

For dependency maintenance review requirements.in and regenerate requirements.txt with `uv pip compile requirements.in --upgrade --generate-hashes -o requirements.txt` under Python 3.11. Review all transitive changes and run scripts/check.sh before merging.

## Candidate builds and revision history

The local build tags are blu-candidate and blu-point:candidate-<short SHA>. They remain local to the builder. On a sync job the SHA refers to the base checkout with the proposed metadata applied. Release verification rebuilds from the exact reviewed main commit. Candidate jobs never publish images. The release workflow accepts numeric X.Y.Z versions only. Do not dispatch a previous version to roll back a deployment.

The dashboard retains the last successful GitHub observation in SQLite across restarts and flags failed checks. The displayed time records a successful metadata lookup, independently of any merge. On the next detected change the PR preserves the prior pin in upstream.previous.json and reports counts of likely documentation, dependency and interface changes using filenames available in GitHub's compare response. Categories can overlap or miss files. Review the linked comparison manually. The previous pin is a history record, not proof of hardware compatibility. Revert an incorrect pin in a reviewed PR and bump the manager version again before publishing.

A sync runner without Docker still runs Python tests and reports the missing build in its summary. Candidate and production verification require Docker. Check the Actions summary and job logs before approval.
