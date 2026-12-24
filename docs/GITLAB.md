# Building on GitLab

`.gitlab-ci.yml` builds the images of a fork that is synced to GitLab. A pipeline runs when the default branch changes. Other branches and merge requests start none.

| Image | Name |
| ----- | ---- |
| App   | `$CI_REGISTRY_IMAGE` (`registry.gitlab.com/<group>/<project>`) |
| Agent | `$CI_REGISTRY_IMAGE/agent` |

Each image is tagged `latest` and with the short commit hash. The app shows the version from `pyproject.toml` with that hash, for example `v2.2.0+4010c7c0`. The images are built for the architecture of the runner, `linux/amd64` on the default GitLab.com runners. The pipeline builds only. The tests run on GitHub.

## Setup

1. The container registry and CI/CD are enabled in the project (**Settings > General > Visibility, project features, permissions**).
2. A runner accepts untagged jobs and can run Docker-in-Docker. The GitLab.com runners do. A self-managed Docker runner needs `privileged = true` and `/certs/client` in `volumes`.
3. The default branch in GitLab is `main`.
4. For a GitLab pull mirror, **Trigger pipelines for mirror updates** is on in the mirror settings. A plain `git push` to GitLab needs nothing else.

No CI/CD variables are needed. The job signs in to the registry with the credentials GitLab gives it.

GitHub is the source of versions. The [release workflow](CONTRIBUTING.md#tests) commits the new version to `main` after the merge, so GitLab builds that version once this commit is synced too.

## Running the images

The Compose files use `ghcr.io/quenary/tugtainer`. They have to name the GitLab image instead:

```yaml
services:
  app:
    image: registry.gitlab.com/<group>/<project>:latest
```

A private project needs `docker login registry.gitlab.com` on the host, with a deploy token that has the `read_registry` scope. Tugtainer reads the same login to check for updates, see [Private registries](PRIVATE_REGISTRIES.md).

The "Update available" tag next to the version compares with the upstream GitHub releases, not with the GitLab registry.
