# GitStore quickstart

Run GitStore locally with Docker Compose. Requires Docker Compose v2.24.4 or later and `make`.

## Set up

```sh
cp env.example .env
make up
```

By default, `PROFILE=dev` runs GitStore with memdb and static users. The Admin GraphQL API is at
`http://localhost:4000/admin/graphql`; raw Git HTTP is at `http://localhost:9000`. The demo user
is `admin` / `admin123`.

Set `PROFILE=prod` for a local production-shaped reference: a three-node Scylla cluster, OIDC,
OPA, and Kratos user directory. It is not a production deployment. The GitStore image selected
by `GITSTORE_TAG` must include [GitStore PR #657](https://github.com/gitstore-dev/GitStore/pull/657),
which is not merged yet.
The prod profile requires the OIDC secrets listed in `.env`; generate each with
`openssl rand -hex 32`.

`PROXY=caddy` is optional and adds an HTTPS front door on ports 80 and 443. For the prod profile,
set `GITSTORE_PROXY_OPERATOR_USERNAME` and `GITSTORE_PROXY_OPERATOR_PASSWORD_HASH` in `.env`;
generate a bcrypt hash with `docker run --rm -it caddy:2.11.7-alpine caddy hash-password`.

Use the same profile and proxy selection for each operation. Stop the old selection before
switching:

```sh
make up PROFILE=prod PROXY=caddy
make logs PROFILE=prod PROXY=caddy
make ps PROFILE=prod PROXY=caddy
make down PROFILE=prod PROXY=caddy
make clean PROFILE=prod PROXY=caddy  # also removes volumes and local data
```

`make config` prints the resolved Compose configuration. Without the proxy, dev API ports are
4000 and 9000. With Caddy, use `https://localhost`.

For GitStore authentication, authorization, and product behavior, use the
[canonical GitStore documentation](https://github.com/gitstore-dev/GitStore) and
[OIDC provider specification](https://github.com/gitstore-dev/GitStore/blob/main/specs/059-optional-oidc-provider/spec.md).
