# secure-fastapi-template

A GitHub template for a small Python API that ships with its security checks already working: tests, scans of the code, dependencies, container and infrastructure, and a deploy to AWS that costs nothing until you choose to run it.

**Status:** work in progress, day 3 of 8. The design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the threat model in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

So far: settings, a health route, errors that say nothing internal, security headers, a 64 KB body limit and JSON logs that only write allow-listed fields. The notes storage layer is in, with every read and delete scoped to the caller. Its routes arrive with auth, then the container, the security scans and the AWS deploy.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```
make install   # uv sync --locked
make check     # ruff, mypy --strict, pytest with a 90% coverage floor
make run       # http://localhost:8000/health
```

Settings come from `APP_` environment variables; see [.env.example](.env.example).

## License

[MIT](LICENSE)
