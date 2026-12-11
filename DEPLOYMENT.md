# GitHub Pages

The deployable site is the existing static capture in `faithful/`. No npm build or Python capture is needed for publishing; the workflow checks all eleven HTML entry points, stages that directory as the site root, adds `.nojekyll`, and uploads it to GitHub Pages. The comparison reports and scripts are not published.

## One-time setup

1. Merge the Pages setup pull request into `main`.
2. In the repository, open **Settings → Pages → Build and deployment → Source → GitHub Actions**.
3. In **Actions**, select **Build and deploy portfolio** and choose **Run workflow** on `main` if no successful deployment has happened.
4. Open the URL reported by the deployment (expected: https://fredrik-oberg.github.io/martin-portfolio/).

This repository is private. GitHub Pages from private personal repositories requires an eligible paid GitHub plan; a Pages site can be public even when its source repository is private. Confirm that public publication of the captured content is appropriate before enabling Pages. Do not change repository visibility merely to enable Pages without approval.

## Updates

Push changes to `main` (or merge a pull request) to rebuild and deploy automatically. Pull requests run the preparation checks without deploying. The workflow never recaptures Wix, so it cannot overwrite manual fixes or user-provided images.

## Limitations

This publishes the current static candidate, not a verified final migration. Large embedded HTML/media, responsive behavior, internal navigation under the repository URL prefix, and missing images still need browser validation. See FIDELITY.md for known limitations. No redesign or content changes are included in this setup.
